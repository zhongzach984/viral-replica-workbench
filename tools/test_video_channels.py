"""Channel descriptions, templates, response handling and safety rules (offline)."""
import datetime
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from console import config, gateway, video_channels as vc  # noqa: E402

E = vc.engine
IMAGES = ["https://m.example/1.png", "https://m.example/2.png"]
REQUEST = {"model": "x", "prompt": "图1 {duration} 走进店里", "duration": 6, "ratio": "9:16", "images": IMAGES,
           "reference_videos": ["https://m.example/v.mp4"]}


def spec(channel, **values):
    base = {**vc.DEFAULTS, "VIDEO_CUSTOM_SPEC": json.dumps(vc.EXAMPLE), "VIDEO_CUSTOM_BASE_URL": "https://api.example.com",
            "VIDEO_CUSTOM_MODEL": "some-model", **values}
    return vc.build(channel, base)


class Http:
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append((method, url, headers, body))
        status, payload = self.answers.pop(0)
        if isinstance(payload, Exception):
            raise payload
        return status, payload if isinstance(payload, bytes) else json.dumps(payload).encode()


def client(channel, *answers, **values):
    http = Http(*answers)
    return E.ProviderClient(spec(channel, **values), "KEY", http=http, sleep=lambda _: None), http


class RequestTests(unittest.TestCase):
    def test_each_platform_request_matches_its_documentation(self):
        content = [{"type": "text", "text": REQUEST["prompt"]},
                   *[{"type": "image_url", "image_url": {"url": u}, "role": "reference_image"} for u in IMAGES],
                   {"type": "video_url", "video_url": {"url": "https://m.example/v.mp4"}, "role": "reference_video"}]
        expected = {
            "fal": ("https://queue.fal.run/bytedance/seedance-2.0/reference-to-video", "Key KEY", {
                "prompt": REQUEST["prompt"], "image_urls": IMAGES, "video_urls": ["https://m.example/v.mp4"], "duration": "6",
                "aspect_ratio": "9:16", "resolution": "720p", "generate_audio": True}, {"request_id": "T"}),
            "ark": ("https://ark.ap-southeast.bytepluses.com/api/v3/contents/generations/tasks", "Bearer KEY", {
                "model": "dreamina-seedance-2-0-260128", "content": content, "ratio": "9:16", "duration": 6,
                "resolution": "720p", "generate_audio": True, "watermark": False}, {"id": "T"}),
            "kling": ("https://api-singapore.klingai.com/omni-video/kling-4.0", "Bearer KEY", {
                "contents": [{"type": "prompt", "text": REQUEST["prompt"]},
                             {"type": "refer_image", "url": IMAGES[0], "id": "image_1"},
                             {"type": "refer_image", "url": IMAGES[1], "id": "image_2"},
                             {"type": "feature_video", "url": "https://m.example/v.mp4", "id": "video_1"}],
                "settings": {"duration": 6, "aspect_ratio": "9:16", "resolution": "720p", "audio": "native"}},
                {"code": 0, "data": {"id": "T"}}),
            "minimax": ("https://api.minimax.io/v2/video_generation", "Bearer KEY", {
                "model": "MiniMax-H3", "content": content, "ratio": "9:16", "duration": 6, "resolution": "768P"}, {"task_id": "T"}),
        }
        for channel, (url, auth, body, answer) in expected.items():
            with self.subTest(channel):
                c, http = client(channel, (200, answer))
                self.assertEqual(c.create_video(REQUEST), "T")
                method, sent_url, headers, raw = http.calls[0]
                self.assertEqual((method, sent_url, headers["Authorization"]), ("POST", url, auth))
                self.assertEqual(json.loads(raw), body)

    def test_custom_platform_omits_empty_media_and_covers_short_lists_of_durations(self):
        c, http = client("video_custom", (200, {"data": {"task_id": 7}}))
        self.assertEqual(c.create_video({**REQUEST, "reference_videos": []}), "7")
        body = json.loads(http.calls[0][3])
        self.assertNotIn("videos", body)
        self.assertEqual(body["duration"], 10)

    def test_inline_media_is_read_at_submission_and_bound_to_its_hash(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "a.png"
            path.write_bytes(b"image-bytes")
            for channel, start in (("ark", "data:image/png;base64,"), ("kling", "aW1h")):
                uploaded = E.ProviderUploader(spec(channel), "KEY", {}).upload(path)["url"]
                self.assertNotIn("aW1h", uploaded)
                c, _ = client(channel)
                text = json.dumps(c.request_body({**REQUEST, "images": [uploaded], "reference_videos": []}))
                self.assertIn('"' + start, text)
            path.write_bytes(b"changed")
            with self.assertRaises(E.SubmissionRejected):
                c.request_body({**REQUEST, "images": [uploaded]})


class OutcomeTests(unittest.TestCase):
    def test_refusals_are_definite_and_ambiguous_failures_are_not(self):
        for status in (400, 401, 402, 404, 422, 429):
            with self.subTest(status), self.assertRaises(E.SubmissionRejected):
                client("fal", (status, {"detail": "no"}))[0].create_video(REQUEST)
        for answer in ((500, {}), (408, {}), (0, TimeoutError("t")), (200, {"unexpected": 1})):
            with self.subTest(answer), self.assertRaises(E.ProviderError) as caught:
                c, http = client("fal", answer)
                c.create_video(REQUEST)
            self.assertNotIsInstance(caught.exception, E.SubmissionRejected)
            self.assertEqual(len(http.calls), 1, "a paid request must never be retried")
        with self.assertRaises(E.SubmissionRejected):
            client("kling", (200, {"code": 1201, "message": "Invalid parameter"}))[0].create_video(REQUEST)

    def test_status_of_each_platform(self):
        done = {"ark": {"status": "succeeded", "content": {"video_url": "https://v/x.mp4"}},
                "kling": {"code": 0, "data": [{"status": "succeeded", "outputs": [{"type": "image", "url": "no"}, {"type": "video", "url": "https://v/x.mp4"}]}]},
                "minimax": {"task": {"status": "succeeded", "content": {"url": "https://v/x.mp4"}}}}
        wait = {"ark": {"status": "queued"}, "kling": {"code": 0, "data": [{"status": "submitted"}]}, "minimax": {"task": {"status": "running"}}}
        bad = {"ark": {"status": "failed", "error": {"message": "why"}}, "kling": {"code": 0, "data": [{"status": "failed", "message": "why"}]},
               "minimax": {"task": {"status": "failed", "error": {"message": "why"}}}}
        for channel in done:
            with self.subTest(channel):
                c, _ = client(channel, (200, wait[channel]), (200, done[channel]), (200, bad[channel]))
                self.assertEqual(c.get_status("T")["status"], "running")
                self.assertEqual(c.get_status("T"), {"status": "completed", "video_url": "https://v/x.mp4"})
                failed = c.get_status("T")
                self.assertEqual(failed["status"], "failed")
                self.assertIn("why", failed["error_message"])

    def test_fal_reads_the_result_from_its_own_host_only(self):
        app = "https://queue.fal.run/bytedance/seedance-2.0/requests/T"
        for link, expected in ((app + "/response", app + "/response"), ("https://evil.example/steal", app + "/response")):
            c, http = client("fal", (202, {"status": "IN_PROGRESS"}), (200, {"status": "COMPLETED", "response_url": link}),
                             (200, {"video": {"url": "https://v/x.mp4"}}))
            self.assertEqual(c.get_status("T")["status"], "running")
            self.assertEqual(c.get_status("T")["video_url"], "https://v/x.mp4")
            self.assertEqual([x[1] for x in http.calls], [app + "/status", app + "/status", expected])
        c, _ = client("fal", (200, {"status": "COMPLETED"}), (422, {"detail": [{"msg": "face not allowed"}]}))
        self.assertIn("face not allowed", c.get_status("T")["error_message"])

    def test_unknown_status_is_explained_and_network_trouble_is_retryable(self):
        from console import remote_query
        c, _ = client("ark", (200, {"status": "thinking"}))
        self.assertIn("thinking", c.get_status("T")["error_message"])
        for answer in ((503, {}), (0, OSError("reset"))):
            c, http = client("ark", *[answer] * 3)
            with self.assertRaises(E.ProviderError) as caught:
                c.get_status("T")
            self.assertEqual(len(http.calls), 3)
            self.assertTrue(remote_query.transient({"type": "ProviderError", "message": str(caught.exception)}, "failed"))

    def test_connection_check_never_creates_a_task(self):
        for answer, expected in (((401, {}), "Key 无效"), ((200, {"code": 1002, "message": "Authentication failed"}), "Key 无效"),
                                 ((404, {"error": {"message": "task not found"}}), "连得上，Key 没有被拒绝"), ((0, OSError("x")), "网络失败")):
            c, http = client("ark", answer)
            self.assertEqual(c.check()["status"], expected)
            self.assertEqual(http.calls[0][0], "GET")


class MediaTests(unittest.TestCase):
    STORAGE = {"S3_ENDPOINT": "https://s3.amazonaws.com", "S3_REGION": "us-east-1", "S3_BUCKET": "examplebucket",
               "S3_ACCESS_KEY_ID": "AKIAIOSFODNN7EXAMPLE", "S3_SECRET_ACCESS_KEY": "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"}

    def test_presigned_url_matches_the_published_aws_example(self):
        url = E.s3_sign("GET", spec("ark", **self.STORAGE)["storage"], self.STORAGE["S3_ACCESS_KEY_ID"], self.STORAGE["S3_SECRET_ACCESS_KEY"],
                        "test.txt", now=datetime.datetime(2013, 5, 24), expires=86400)
        self.assertTrue(url.startswith("https://examplebucket.s3.amazonaws.com/test.txt?"))
        self.assertTrue(url.endswith("X-Amz-Signature=aeeed9bbccd4d02ee5c0109b86d86835f995330da4c265957d157751f604d404"))

    def test_video_needs_a_public_link_unless_storage_is_configured(self):
        need = dict(images=2, video=True, audio=False, seconds=6)
        for channel in ("ark", "kling"):
            with self.assertRaisesRegex(ValueError, "对象存储"):
                vc.preflight(spec(channel), **need)
            self.assertEqual(vc.preflight(spec(channel, **self.STORAGE), **need), [])
        for channel in ("fal", "minimax"):
            self.assertEqual(vc.preflight(spec(channel), **need), [])
        with self.assertRaisesRegex(ValueError, "不支持参考视频"):
            vc.preflight(spec("video_custom"), **need)
        with self.assertRaisesRegex(ValueError, "不支持参考音频"):
            vc.preflight(spec("kling"), images=1, video=False, audio=True, seconds=6)
        self.assertIn("10 秒", vc.preflight(spec("video_custom"), images=1, video=False, audio=False, seconds=6)[0])
        with self.assertRaisesRegex(ValueError, "没填完整"):
            spec("ark", S3_BUCKET="only-this")

    def test_signed_upload_never_sends_the_key_to_the_storage_address(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "a.png"
            path.write_bytes(b"x")
            http = Http((200, {"upload_url": "https://put.example/a", "file_url": "https://cdn.example/a.png"}), (200, b""))
            self.assertEqual(E.ProviderUploader(spec("fal"), "KEY", {}, http=http).upload(path)["url"], "https://cdn.example/a.png")
            self.assertEqual(http.calls[0][2]["Authorization"], "Key KEY")
            self.assertNotIn("KEY", json.dumps(http.calls[1][2]))


class PromptTests(unittest.TestCase):
    def test_reference_names(self):
        rewrite = lambda channel, text: vc.rewrite(spec(channel), text, images=2, videos=1)
        self.assertEqual(rewrite("fal", "@image1 follows @video1. 图2的人，视频1；截图1，图9"), "@Image1 follows @Video1. @Image2 的人，@Video1；截图1，图9")
        self.assertEqual(rewrite("kling", "图1和图2"), "@image_1 和@image_2")
        self.assertEqual(rewrite("ark", "图1 @image1"), "图1 @image1")


class MaiTokenTests(unittest.TestCase):
    TEXT = (ROOT / "docs/video-platforms/mai-token.json").read_text(encoding="utf-8")
    VALUES = {"VIDEO_CUSTOM_SPEC": TEXT, "VIDEO_CUSTOM_BASE_URL": "https://api.mai-token.com", "VIDEO_CUSTOM_MODEL": "sdj-2.0-mini"}

    def test_request_status_and_reference_names(self):
        c, http = client("video_custom", (200, {"id": "task_1", "task_id": "task_1", "status": "queued"}), (200, {"status": "completed", "video_url": "https://v/x.mp4"}),
                         (200, {"status": "failed", "error": {"message": "why"}}), JIMMY_API_KEY="j", **self.VALUES)
        self.assertEqual(c.create_video({**REQUEST, "duration": 4}), "task_1")
        method, url, headers, raw = http.calls[0]
        self.assertEqual((method, url, headers["Authorization"]), ("POST", "https://api.mai-token.com/v1/videos", "Bearer KEY"))
        body = json.loads(raw)
        self.assertEqual((body["duration"], body["ratio"], body["resolution"], body["model"]), (5, "9:16", "720p", "sdj-2.0-mini"))
        self.assertEqual([x.get("role") for x in body["content"]], [None, "reference_image", "reference_image", "reference_video"])
        self.assertEqual(c.get_status("task_1"), {"status": "completed", "video_url": "https://v/x.mp4"})
        self.assertIn("why", c.get_status("task_1")["error_message"])
        text = vc.rewrite(c.spec, "图1和@图2，@image1，视频1，截图1", images=2, videos=1)
        self.assertEqual(text, "@图1 和@图2，@图1，@视频1，截图1")

    def test_sdg_contract(self):
        text = (ROOT / "docs/video-platforms/mai-token-sdg-2.5.json").read_text(encoding="utf-8")
        values = {**self.VALUES, "VIDEO_CUSTOM_SPEC": text, "VIDEO_CUSTOM_MODEL": "sdg-2.5-720p"}
        c, http = client("video_custom", (200, {"id": "T", "task_id": "T", "status": "queued"}), (200, {"status": "completed", "result": {"url": "https://v/x.mp4"}}), **values)
        self.assertEqual(c.create_video(REQUEST), "T")
        self.assertEqual(json.loads(http.calls[0][3]), {"contract_version": "video-v1", "model": "sdg-2.5-720p", "prompt": REQUEST["prompt"], "duration": 6,
            "resolution": "720p", "ratio": "9:16", "references": [*[{"type": "image", "role": "reference_image", "source": u} for u in IMAGES],
            {"type": "video", "role": "reference_video", "source": "https://m.example/v.mp4"}]})
        self.assertEqual(c.get_status("T")["video_url"], "https://v/x.mp4")
        with self.assertRaisesRegex(ValueError, "对象存储"):
            vc.preflight(c.spec, images=1, video=False, audio=False, seconds=6)

    def test_relay_needs_the_viraltok_key(self):
        need = dict(images=1, video=True, audio=False, seconds=6)
        self.assertEqual(vc.preflight(spec("video_custom", JIMMY_API_KEY="j", **self.VALUES), **need), [])
        with self.assertRaisesRegex(ValueError, "对象存储"):
            vc.preflight(spec("video_custom", **self.VALUES), **need)


class SettingsTests(unittest.TestCase):
    def test_bad_descriptions_are_refused(self):
        def change(**parts):
            return json.dumps({**vc.EXAMPLE, **parts})
        for text in ("{", "[]", change(extra=1), change(create={"path": "/x", "task_id": "id", "body": {"a": "{nope}"}}),
                     change(create={"path": "/x", "task_id": "id", "body": {"a": 1}}), change(query={"path": "/x", "video_url": "u"}),
                     change(limits={"durations": []}), change(upload={"kind": "multipart", "url": "http://a.example", "file_url": "url"}),
                     change(headers={"A": "x\r\ny"})):
            with self.subTest(text[:40]), self.assertRaises(ValueError):
                vc.parse_custom(text)
        for bad in ("http://example.com", "ftp://x", "https://u:p@x.com", "javascript:alert(1)"):
            with self.assertRaises(ValueError):
                vc.normalize({"FAL_BASE_URL": bad})
        self.assertEqual(vc.parse_custom(json.dumps(vc.EXAMPLE))["limits"]["durations"], [5, 10])

    def test_saved_on_one_line_and_keys_stay_masked(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(config, "ENV_FILE", Path(folder) / "settings.env"):
            odd = {**vc.EXAMPLE, "label": "平台\u2028甲"}
            config.save({"VIDEO_CUSTOM_SPEC": json.dumps(odd, ensure_ascii=False)})
            self.assertEqual(json.loads(config.get("VIDEO_CUSTOM_SPEC")), odd)
            config.save({"VIDEO_CUSTOM_SPEC": json.dumps(vc.EXAMPLE, indent=2, ensure_ascii=False), "ROUTE_VIDEO": "fal", "FAL_API_KEY": "secret-1234",
                         "S3_SECRET_ACCESS_KEY": "storage-5678"})
            self.assertEqual(json.loads(config.get("VIDEO_CUSTOM_SPEC")), vc.EXAMPLE)
            self.assertEqual(gateway.routes.resolve("video"), {"channel": "fal", "model": vc.PRESETS["fal"]["model"]})
            shown = json.dumps(config.public_view(), ensure_ascii=False)
            self.assertNotIn("secret-1234", shown)
            self.assertNotIn("storage-5678", shown)
            self.assertTrue(gateway.video_list()["fal"]["ready"])
            self.assertFalse(gateway.video_list()["ark"]["ready"])

    def test_original_channel_is_still_the_default(self):
        self.assertEqual(gateway.routes.resolve("video", values=config.DEFAULTS), {"channel": "third_party", "model": "seedance2.0-mini-video"})

    def test_frozen_description_holds_no_key(self):
        frozen = json.dumps(spec("ark", ARK_API_KEY="sk-real", **MediaTests.STORAGE))
        self.assertNotIn("sk-real", frozen)
        self.assertNotIn(MediaTests.STORAGE["S3_SECRET_ACCESS_KEY"], frozen)
        self.assertEqual(vc.digest(json.loads(frozen)), hashlib.sha256(json.dumps(json.loads(frozen), ensure_ascii=False, sort_keys=True).encode()).hexdigest())


class ModelListTests(unittest.TestCase):
    def test_lists_models_and_hides_the_key(self):
        import io
        import urllib.error
        values = {**config.DEFAULTS, "OPENAI_API_KEY": "sk-secretsecret", "OPENAI_BASE_URL": "https://relay.example/v1"}
        with patch.object(config, "load", return_value=values), patch("urllib.request.urlopen") as opened:
            opened.return_value.__enter__.return_value.read.return_value = b'{"data":[{"id":"b"},{"id":"a"}]}'
            self.assertEqual(gateway.available_models("openai"), {"models": ["a", "b"]})
            self.assertEqual(opened.call_args.args[0].full_url, "https://relay.example/v1/models")
            opened.side_effect = urllib.error.HTTPError("u", 401, "", {}, io.BytesIO(b'{"error":{"message":"bad token sk-secretsecret"}}'))
            answer = gateway.available_models("openai")["models_error"]
            self.assertIn("HTTP 401", answer)
            self.assertNotIn("secret", answer)
        self.assertEqual(gateway.available_models("nope"), {})


class RelayTests(unittest.TestCase):
    def test_new_models_get_the_parameters_they_accept(self):
        from console.gateway.adapters import custom
        body = lambda model: custom.reason_body({"model": model}, [], temperature=.4, max_tokens=9)
        self.assertEqual(body("gpt-5.6-sol"), {"model": "gpt-5.6-sol", "messages": [], "max_completion_tokens": 9})
        self.assertEqual(body("deepseek-v4.1-flash")["max_tokens"], 9)

    def test_image_task_is_waited_for_and_never_resubmitted(self):
        from console.gateway.adapters import official
        from console.gateway.errors import ImageError
        answers = [b'{"status":"in_progress"}', b'{"status":"completed","data":[{"url":"https://x/a.png"}]}']
        with patch("urllib.request.urlopen") as opened, patch.object(official.time, "sleep"):
            opened.return_value.__enter__.return_value.read.side_effect = answers
            done = official._finish_relay_task({"task_id": "T1", "status": "queued"}, "https://r.example/v1/images/edits", "k", {})
            self.assertEqual(done["data"][0]["url"], "https://x/a.png")
            self.assertTrue(all(c.args[0].full_url == "https://r.example/v1/images/generations/T1" and c.args[0].get_method() == "GET" for c in opened.call_args_list))
            with self.assertRaisesRegex(ImageError, "why"):
                official._finish_relay_task({"task_id": "T1", "status": "failed", "error": {"message": "why"}}, "https://r.example/v1/images/edits", "k", {})
        from console.gateway.adapters.official import _multipart
        preview = {"model": "m", "prompt": "p", "images": [], "size": "1024x1024"}
        self.assertIn(b'name="async"', _multipart(preview, relay=True)[0])
        self.assertNotIn(b'name="async"', _multipart(preview)[0])
        direct = {"data": [{"b64_json": "x"}]}
        self.assertIs(official._finish_relay_task(direct, "u", "k", {}), direct)


class TranscriptionDeviceTests(unittest.TestCase):
    def test_missing_gpu_libraries_mean_cpu(self):
        import ctypes
        from console import asr
        with patch.object(ctypes, "CDLL", side_effect=OSError("cublas64_12.dll")):
            self.assertEqual(asr._device(), "cpu")
        with patch.object(ctypes, "CDLL"):
            self.assertEqual(asr._device(), "auto")


if __name__ == "__main__":
    unittest.main()
