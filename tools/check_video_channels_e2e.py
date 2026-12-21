"""Run every video channel end to end against fake platforms on this computer.

Real: preview, packaging, confirmation, FFmpeg, uploads, the engine subprocess,
polling and download. Fake: only the platforms, on 127.0.0.1. No key, no cost.
Run: python tools/check_video_channels_e2e.py
"""
import base64
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from PIL import Image  # noqa: E402
from console import config, director, gateway, jimmy_bridge as bridge, jobs, store, video_channels as vc  # noqa: E402

KEY = "local-test-key"
FILES, CREATED, POLLS = {}, [], {}
VIDEO = b""
REJECT = {"on": False}


class Platform(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, value, status=200, kind="application/json"):
        raw = value if isinstance(value, bytes) else json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def body(self):
        return self.rfile.read(int(self.headers.get("Content-Length") or 0))

    @property
    def origin(self):
        return "http://" + self.headers["Host"]

    def authorized(self):
        return (self.headers.get("Authorization") or "").endswith(" " + KEY)

    def do_PUT(self):
        assert not self.headers.get("Authorization"), "the platform key was sent to storage"
        FILES[self.path.split("?")[0]] = self.body()
        self.reply(b"")

    def do_POST(self):
        raw = self.body()
        if not self.authorized():
            return self.reply({"message": "invalid api key"}, 401)
        if self.path.startswith("/fal-upload"):
            name = "/files/" + json.loads(raw)["file_name"]
            return self.reply({"upload_url": self.origin + name, "file_url": self.origin + name})
        if REJECT["on"]:
            return self.reply({"error": {"message": "insufficient balance"}}, 402)
        channel = self.path.split("/")[1]
        CREATED.append((channel, json.loads(raw)))
        task = f"task-{len(CREATED)}"
        self.reply({"fal": {"request_id": task, "status": "IN_QUEUE"}, "ark": {"id": task}, "kling": {"code": 0, "data": {"id": task}},
                    "minimax": {"task_id": task}, "custom": {"data": {"task_id": task}}}[channel])

    def do_GET(self):
        if self.path.startswith("/result.mp4"):
            assert not self.headers.get("Authorization"), "the platform key was sent to the download address"
            return self.reply(VIDEO, kind="video/mp4")
        if not self.authorized():
            return self.reply({"message": "invalid api key"}, 401)
        channel, link = self.path.split("/")[1], self.origin + "/result.mp4"
        if self.path.endswith("/response"):
            return self.reply({"video": {"url": link}})
        POLLS[self.path] = POLLS.get(self.path, 0) + 1
        done = POLLS[self.path] > 1
        self.reply({
            "fal": {"status": "COMPLETED", "response_url": self.origin + self.path.replace("/status", "/response")} if done else {"status": "IN_PROGRESS"},
            "ark": {"status": "succeeded", "content": {"video_url": link}} if done else {"status": "running"},
            "kling": {"code": 0, "data": [{"status": "succeeded", "outputs": [{"type": "video", "url": link}]} if done else {"status": "processing"}]},
            "minimax": {"task": {"status": "succeeded", "content": {"url": link}} if done else {"status": "queued"}},
            "custom": {"data": {"status": "SUCCESS", "url": link} if done else {"status": "IN_PROGRESS"}}}[channel])


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)


def seconds(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         check=True, capture_output=True, text=True)
    return float(out.stdout)


def project(source, mode):
    pid = store.create("e2e")["id"]
    folder = store.project_dir(pid)
    (folder / "source/source.mp4").write_bytes(source.read_bytes())
    Image.new("RGB", (720, 1280), "blue").save(folder / "assets/board.png")
    Image.new("RGB", (720, 1280), "green").save(folder / "assets/original.png")
    prompt = "图1 提供目标画面" + ("；视频1 提供动作。" if mode == "video" else "。")
    segment = dict(id="d1", cells=["c01"], mode=mode, images=["c01"], gen_images=["c01"], prompt=prompt, check=["保持人物身份"],
                   timeline=[{"cells": ["c01"], "text": "Stand still."}], source_start=1.0, source_end=6.5, source_seconds=5.5,
                   target_seconds=6, duration=6, stretch=6 / 5.5, inputs_sig="e2e")
    store.update(pid, lambda d: d.update(source={"file": "source/source.mp4"}, director={"format_version": 3, "segments": [segment]},
                 storyboard={"cells": [dict(id="c01", start=1.0, end=6.5, file="assets/original.png")]}, breakdown={"overlays": []}))
    return pid


def run(pid, channel):
    record = gateway.video_preview(pid, "d1", override=channel)
    gateway.video_confirm(pid, "d1", record["rev"], record["job_sha256"])
    for _ in range(300):
        current = store.load(pid)["runs"]["d1"][-1]
        if current["state"] in {"completed", "failed", "unknown"} and jobs.snapshot(pid).get(f"gen:d1:{record['rev']}", {}).get("state") != "running":
            return record, current
        time.sleep(.2)
    raise AssertionError(f"{channel}: timed out in state {current['state']}")


def main():
    global VIDEO
    with tempfile.TemporaryDirectory() as temp:
        temp = Path(temp)
        # 1080x1920 checks that an oversized reference clip is shrunk where needed.
        ffmpeg("-f", "lavfi", "-i", "testsrc2=s=1080x1920:r=30:d=8", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", temp / "source.mp4")
        ffmpeg("-f", "lavfi", "-i", "color=red:s=360x640:r=24:d=10", "-c:v", "libx264", "-pix_fmt", "yuv420p", temp / "result.mp4")
        VIDEO = (temp / "result.mp4").read_bytes()
        server = ThreadingHTTPServer(("127.0.0.1", 0), Platform)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        origin = f"http://127.0.0.1:{server.server_port}"
        vc.PRESETS["fal"]["protocol"]["upload"]["url"] = origin + "/fal-upload"
        custom = {**vc.EXAMPLE, "label": "测试中转站", "limits": {"durations": [5, 10], "max_images": 4, "video": False, "audio": False}}
        settings = {"VIDEO_CUSTOM_SPEC": json.dumps(custom, indent=1), "VIDEO_CUSTOM_MODEL": "relay-model", "S3_ENDPOINT": origin, "S3_REGION": "auto",
                    "S3_BUCKET": "bucket", "S3_ADDRESSING": "path", "S3_ACCESS_KEY_ID": "a", "S3_SECRET_ACCESS_KEY": "b"}
        for channel, path in {"fal": "fal", "ark": "ark", "kling": "kling", "minimax": "minimax", "video_custom": "custom"}.items():
            settings[channel.upper() + "_BASE_URL"], settings[channel.upper() + "_API_KEY"] = f"{origin}/{path}", KEY
        call = bridge._call
        quick = lambda args, *a, **k: call([*args, "--poll-interval", "0.1"] if args[1] in ("generate", "resume") else args, *a, **k)
        fixture = [patch.object(director, "build_storyboard"), patch.object(director, "require_ready"),
                   patch.object(director, "segment_inputs_sig", return_value="e2e"),
                   patch.object(director, "refresh_prompt_status"),
                   patch.object(director, "references", return_value=[{"file": "assets/board.png", "key": "c01", "cell": "c01", "label": "图1"}]),
                   patch.object(bridge, "_call", side_effect=quick), patch.object(bridge, "UPLOAD_RETRY_DELAYS", ()),
                   patch.object(config, "ENV_FILE", temp / "settings.env"), patch.object(config, "PROJECTS_DIR", temp / "projects"),
                   patch.dict(os.environ, {"no_proxy": "127.0.0.1", "NO_PROXY": "127.0.0.1"})]
        for item in fixture:
            item.start()
        config.PROJECTS_DIR.mkdir()
        for with_storage in (True, False):
            config.save({**settings, **({} if with_storage else {k: "" for k in settings if k.startswith("S3_")})})
            if not with_storage:  # blank secrets keep their old value in Settings, so remove them here
                text = config.ENV_FILE.read_text()
                config.ENV_FILE.write_text("\n".join(x for x in text.splitlines() if not x.startswith("S3_")) + "\n")
            for channel in vc.PRESETS:
                mode = "image" if channel == "video_custom" or not with_storage else "video"
                before = len(CREATED)
                pid = project(temp / "source.mp4", mode)
                record, done = run(pid, channel)
                assert done["state"] == "completed", (channel, done.get("error"))
                assert len(CREATED) == before + 1, f"{channel}: submitted more than once"
                body = CREATED[-1][1]
                result = store.project_dir(pid) / done["result"]
                assert abs(seconds(result) - (6 if channel == "video_custom" else 10)) < .2, seconds(result)
                state = (store.project_dir(pid) / done["run_dir"] / "state.json").read_text()
                assert KEY not in state and len(state) < 20000
                text = json.dumps(body, ensure_ascii=False)
                if mode == "video":
                    clip = next(v for k, v in reversed(FILES.items()) if k.endswith(".mp4"))
                    (temp / "clip.mp4").write_bytes(clip)
                    size = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0",
                                           str(temp / "clip.mp4")], capture_output=True, text=True).stdout.strip()
                    assert size == ("720,1280" if channel in ("fal", "ark") else "1080,1920"), (channel, size)
                    assert abs(seconds(temp / "clip.mp4") - 6) < .1
                elif channel != "fal":
                    encoded = text.split(";base64,")[1].split('"')[0] if ";base64," in text else (body.get("contents") or [{}, {}])[1].get("url", "")
                    if not with_storage:
                        assert base64.b64decode(encoded).startswith(b"\x89PNG"), channel
                print(f"通过：{channel:<13} {'原片视频+图' if mode == 'video' else '只用图片'}  {'对象存储' if with_storage else '无对象存储'}  计费 {record['billing_seconds']} 秒")
        # Refused before creation: one attempt, clear reason, nothing to recover.
        REJECT["on"] = True
        before = len(CREATED)
        _, failed = run(project(temp / "source.mp4", "image"), "ark")
        assert failed["state"] == "failed" and "insufficient balance" in failed["error"] and not failed["retryable"] and len(CREATED) == before
        print("通过：余额不足时明确失败，不重复提交")
        REJECT["on"] = False
        # A changed Settings page must not redirect an existing task, and an edited record is refused.
        pid = project(temp / "source.mp4", "image")
        record = gateway.video_preview(pid, "d1", override="ark")
        path = store.project_dir(pid) / record["package"] / "video-provider.json"
        path.write_text(path.read_text().replace("/ark", "/elsewhere"))
        try:
            gateway.video_confirm(pid, "d1", record["rev"], record["job_sha256"])
            raise AssertionError("an edited channel record was accepted")
        except gateway.GatewayError as exc:
            assert "改动" in str(exc)
        print("通过：渠道记录被改动后拒绝提交")
        assert gateway.test_connection("ark")["status"].startswith("连得上")
        config.save({"ARK_API_KEY": "wrong"})
        assert gateway.test_connection("ark")["status"] == "Key 无效"
        print("通过：测试连接能分辨 Key 对错")
        for item in reversed(fixture):
            item.stop()
        server.shutdown()


if __name__ == "__main__":
    main()
