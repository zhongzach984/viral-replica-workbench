"""One configurable client for asynchronous video APIs.

A channel is described by data (see console/video_channels.py): how to create a
task, how to query it, where the task id / status / video URL are, and how local
media reaches the platform. Nothing here is specific to a vendor. Keys are read
from the env file at run time and are never part of the channel description.

Only the standard library is imported at module level, so the console can reuse
the template and path helpers without loading the network helpers.
"""
from __future__ import annotations

import base64
import datetime
import hashlib
import hmac
import json
import mimetypes
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urljoin, urlparse
from urllib.request import Request
import uuid

SCHEMA = "video-provider.v1"
MAX_JSON = 8 * 1024 * 1024
MAX_INLINE = 40 * 1024 * 1024
INLINE_PREFIX = "inline-file:"
USER_AGENT = "ViralReplicaWorkbench/1"
LOOPBACK = {"127.0.0.1", "localhost", "::1"}
SUCCESS = {"completed", "complete", "succeeded", "succeed", "success", "successful", "done", "finished", "ok"}
FAILED = {"failed", "fail", "failure", "error", "cancelled", "canceled", "expired", "rejected", "aborted", "timeout"}
RUNNING = {"pending", "queued", "queueing", "queuing", "in_queue", "submitted", "submitting", "created", "starting",
           "preparing", "waiting", "processing", "running", "generating", "in_progress", "not_start"}
SCALARS = {"model", "model_app", "prompt", "duration", "ratio", "resolution", "width", "height",
           "image", "image1", "image2", "image3", "image4", "video", "audio"}
LISTS = {"images", "videos", "audios"}
EACH = {"url", "n"}
MEDIA_FIELDS = {"image": "images", "video": "reference_videos", "audio": "reference_audios"}
_TOKEN = re.compile(r"\{([a-z_]+[1-4]?)(?::(str|int))?\}")
_STEP = re.compile(r"([^\[\]]*)(?:\[([^=\]]+)=([^\]]+)\])?")
_OMIT = object()


class ProviderError(RuntimeError):
    """A request failed; whether anything was created is stated in the message."""


class SubmissionRejected(ProviderError):
    """The platform answered and definitely did not accept the task."""


class ConfigError(ValueError):
    """The channel description cannot be used."""


# ---------- templates and response paths ----------

def _render(node: Any, values: dict[str, Any]) -> Any:
    if isinstance(node, str):
        whole = _TOKEN.fullmatch(node)
        if whole:
            value = values.get(whole[1])
            if value is None or value == []:
                return _OMIT
            return {"str": str, "int": int, None: lambda v: v}[whole[2]](value)
        # One pass only: braces inside the prompt are never treated as fields.
        return _TOKEN.sub(lambda m: str(values[m[1]]) if values.get(m[1]) is not None else "", node)
    if isinstance(node, list):
        result = []
        for item in node:
            if isinstance(item, dict) and "$each" in item:
                for n, url in enumerate(values.get(item["$each"]) or [], 1):
                    result.append(_render(item["item"], {**values, "url": url, "n": n}))
                continue
            value = _render(item, values)
            if value is not _OMIT:
                result.append(value)
        return result
    if isinstance(node, dict):
        if "$if" in node:
            branch = "then" if values.get(node["$if"]) else "else"
            return _render(node[branch], values) if branch in node else _OMIT
        rendered = {key: _render(value, values) for key, value in node.items()}
        return {key: value for key, value in rendered.items() if value is not _OMIT}
    return node


def render(template: Any, values: dict[str, Any]) -> Any:
    result = _render(template, values)
    return {} if result is _OMIT else result


def check_template(node: Any, *, each: bool = False, where: str = "create.body") -> None:
    if isinstance(node, str):
        for name, _ in _TOKEN.findall(node):
            if name not in SCALARS | LISTS and not (each and name in EACH):
                raise ConfigError(f"{where} 里有不认识的占位符 {{{name}}}")
    elif isinstance(node, list):
        for item in node:
            if isinstance(item, dict) and "$each" in item:
                if item["$each"] not in LISTS or "item" not in item:
                    raise ConfigError(f'{where} 里的 $each 只能是 images / videos / audios，并且要有 "item"')
                check_template(item["item"], each=True, where=where)
            else:
                check_template(item, each=each, where=where)
    elif isinstance(node, dict):
        if "$each" in node:
            raise ConfigError(f"{where} 里的 $each 只能放在数组 [ ] 里")
        if "$if" in node:
            if node["$if"] not in SCALARS | LISTS or "then" not in node:
                raise ConfigError(f'{where} 里的 $if 要写素材或参数名，并且要有 "then"')
        for key, value in node.items():
            if key != "$if":
                check_template(value, each=each, where=where)


def lookup(payload: Any, path: str) -> Any:
    """``data.0.outputs[type=video].url``: keys, list indexes and one list filter."""
    current = payload
    for step in path.split("."):
        match = _STEP.fullmatch(step)
        if not match:
            return None
        name, key, wanted = match.groups()
        if name:
            if isinstance(current, dict):
                current = current.get(name)
            elif isinstance(current, list) and name.isdigit() and int(name) < len(current):
                current = current[int(name)]
            else:
                return None
        if key is not None:
            current = next((x for x in current if isinstance(x, dict) and str(x.get(key)) == wanted), None) \
                if isinstance(current, list) else None
        if current is None:
            return None
    return current


def first(payload: Any, paths: Any) -> Any:
    for path in [paths] if isinstance(paths, str) else paths or []:
        value = lookup(payload, path)
        if value not in (None, "", [], {}):
            return value
    return None


def _message(payload: Any, paths: Any = None) -> str:
    value = first(payload, paths) or first(payload, [
        "error.message", "error.msg", "message", "msg", "detail.0.msg", "detail", "error", "base_resp.status_msg"])
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False)
    return str(value or "平台没有说明原因")[:600]


def rewrite_tokens(prompt: str, tokens: dict[str, str] | None, counts: dict[str, int]) -> str:
    """Name references the way this platform expects; only numbers that exist are touched."""
    chinese = {"image": "图", "video": "视频", "audio": "音频"}
    for kind, token in (tokens or {}).items():
        def swap(match: re.Match) -> str:
            n = int(match[1])
            if not 1 <= n <= counts.get(kind, 0):
                return match[0]
            after = prompt[match.end():match.end() + 1]
            return token.replace("{n}", str(n)) + (" " if re.match(r"[A-Za-z0-9_\u4e00-\u9fff]", after) else "")
        # “截图1” and similar words are prose, not references.
        prompt = re.sub(rf"(?:@{kind}|@?(?<![截插配]){chinese[kind]})(\d+)", swap, prompt, flags=re.I)
    return prompt


def request_duration(spec: dict[str, Any], seconds: int) -> int:
    """The shortest length this platform can generate that covers the segment."""
    allowed = sorted(spec["limits"]["durations"])
    return next((n for n in allowed if n >= seconds), 0)


# ---------- addresses ----------

def is_loopback(url: str) -> bool:
    return (urlparse(url).hostname or "") in LOOPBACK


def check_url(url: Any, where: str) -> str:
    parsed = urlparse(url) if isinstance(url, str) else None
    if (not parsed or not parsed.hostname or parsed.username or parsed.password or parsed.fragment
            or any(c.isspace() for c in url)
            or not (parsed.scheme == "https" or parsed.scheme == "http" and is_loopback(url))):
        raise ConfigError(f"{where} 必须是 https:// 开头的地址（只有本机地址可以用 http://）")
    return url


def _same_host(url: str, base: str) -> bool:
    a, b = urlparse(url), urlparse(base)
    return (a.scheme, a.hostname, a.port) == (b.scheme, b.hostname, b.port)


def _fill(path: str, values: dict[str, str]) -> str:
    for key, value in values.items():
        if ".." in value.split("/"):
            raise ConfigError("模型名或任务号不正确")
        path = path.replace("{" + key + "}", quote(value, safe="/" if key.startswith("model") else ""))
    return path


# ---------- transport ----------

def _http(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float) -> tuple[int, bytes]:
    from seedance_submit import _build_https_opener, _read_limited_body
    request = Request(url, data=body, headers={"User-Agent": USER_AGENT, "Accept": "application/json", **headers},
                      method=method)
    try:
        with _build_https_opener().open(request, timeout=timeout) as response:
            return response.status, _read_limited_body(response, MAX_JSON)
    except HTTPError as exc:
        return exc.code, _read_limited_body(exc, MAX_JSON)


def _json(raw: bytes) -> Any:
    try:
        return json.loads(raw.decode("utf-8")) if raw.strip() else {}
    except ValueError:
        return None


def _payload(raw: bytes) -> Any:
    value = _json(raw)
    return {"message": raw.decode("utf-8", "replace").strip()[:600]} if value is None else value


class ProviderClient:
    """Same surface as JimmyClient, driven by a channel description."""

    def __init__(self, spec: dict[str, Any], key: str, *, http: Callable = _http,
                 download: Callable[[str, Path], None] | None = None, sleep: Callable[[float], None] = time.sleep):
        self.spec, self.key, self.http, self.sleep = spec, key, http, sleep
        self.label, self.base = spec["label"], spec["base_url"].rstrip("/")
        self.download = download or self._download

    def _headers(self) -> dict[str, str]:
        return {name: value.replace("{key}", self.key) for name, value in self.spec["headers"].items()}

    def _url(self, path: str, task_id: str = "") -> str:
        model = self.spec["model"]
        return self.base + _fill(path, {"model_app": "/".join(model.split("/")[:2]), "model": model, "task_id": task_id})

    def request_body(self, request: dict[str, Any]) -> dict[str, Any]:
        media = {kind: [self._expand(kind, item) for item in request.get(field) or []]
                 for kind, field in MEDIA_FIELDS.items()}
        ratio = request["ratio"]
        images = media["image"]
        width, height = {"9:16": (720, 1280), "16:9": (1280, 720), "1:1": (720, 720)}[ratio]
        values = {"model": self.spec["model"], "model_app": "/".join(self.spec["model"].split("/")[:2]),
                  "prompt": request["prompt"], "duration": request_duration(self.spec, request["duration"]),
                  "ratio": ratio, "resolution": self.spec.get("resolution") or None, "width": width, "height": height,
                  "images": images, "videos": media["video"], "audios": media["audio"],
                  "image": images[0] if images else None, "video": (media["video"] or [None])[0],
                  "audio": (media["audio"] or [None])[0],
                  **{f"image{n}": images[n - 1] if len(images) >= n else None for n in range(1, 5)}}
        return render(self.spec["create"]["body"], values)

    def _expand(self, kind: str, item: str) -> str:
        """Inline media is read only when sending, so state.json never holds megabytes of base64."""
        if not item.startswith(INLINE_PREFIX):
            return item
        digest, path = item[len(INLINE_PREFIX):].split(":", 1)
        raw = Path(path).read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise SubmissionRejected("参考素材在提交前被改动过，没有提交，也没有产生费用")
        encoded = base64.b64encode(raw).decode()
        return encoded if self.spec["media"][kind] == "base64" else f"data:{_mime(Path(path))};base64,{encoded}"

    def create_video(self, request: dict[str, Any]) -> str:
        create = self.spec["create"]
        body = json.dumps(self.request_body(request), ensure_ascii=False).encode()
        try:
            status, raw = self.http(create.get("method", "POST"), self._url(create["path"]),
                                    {**self._headers(), "Content-Type": "application/json"}, body, 180)
        except (URLError, TimeoutError, OSError) as exc:
            raise ProviderError(f"{self.label}：提交后连接中断，不确定任务是否已创建，不会自动重试（{exc}）") from exc
        payload = _payload(raw)
        if status != 408 and 300 <= status < 500:
            hint = {401: "，请检查 Key", 403: "，请检查 Key 和模型权限", 402: "，请检查余额", 404: "，请检查地址和模型名",
                    429: "，请求太频繁或并发已满"}.get(status, "")
            raise SubmissionRejected(f"{self.label} 没有接受这个任务（HTTP {status}{hint}）：{_message(payload, create.get('error'))}")
        if status == 408 or status >= 500:
            raise ProviderError(f"{self.label}：HTTP {status}，不确定任务是否已创建，不会自动重试：{_message(payload)}")
        self._check_ok(payload, SubmissionRejected)
        task_id = first(payload, create["task_id"])
        if not isinstance(task_id, (str, int)) or not str(task_id).strip():
            raise ProviderError(f"{self.label} 返回成功，但找不到任务号（按 {create['task_id']} 查找）。"
                                f"可能已经创建任务，请到平台后台核对：{_message(payload)}")
        return str(task_id)

    def _check_ok(self, payload: Any, error: type[Exception]) -> None:
        rule = self.spec.get("ok")
        if rule:
            value = lookup(payload, rule["path"])
            if value is not None and str(value) not in {str(x) for x in rule["values"]}:
                raise error(f"{self.label} 返回错误（{rule['path']}={value}）：{_message(payload)}")

    def _get(self, url: str) -> tuple[int, Any]:
        delay = 1.0
        for attempt in range(3):
            try:
                status, raw = self.http("GET", url, self._headers(), None, 60)
            except (URLError, TimeoutError, OSError) as exc:
                if attempt == 2:
                    raise ProviderError(f"{self.label}：GET transport failed: {exc}") from exc
            else:
                if status != 429 and status < 500:
                    return status, _payload(raw)
                if attempt == 2:
                    raise ProviderError(f"{self.label}：查询暂时失败（HTTP {status}）")
            self.sleep(delay)
            delay *= 2
        raise AssertionError("unreachable")

    def get_status(self, task_id: str) -> dict[str, Any]:
        """Normalize any platform's answer to completed / failed / running."""
        query = self.spec["query"]
        status, payload = self._get(self._url(query["path"], str(task_id)))
        if status >= 300:
            raise ProviderError(f"{self.label}：查询任务失败（HTTP {status}）：{_message(payload)}")
        self._check_ok(payload, ProviderError)
        video = _video_url(first(payload, query["video_url"]))
        failure = first(payload, query.get("error"))
        if not query.get("status"):
            if failure and not video:
                return {"status": "failed", "error_message": _message(payload, query.get("error"))}
            return {"status": "completed", "video_url": video} if video else {"status": "running"}
        raw_state = first(payload, query["status"])
        state = str(raw_state if raw_state is not None else "").strip().lower()
        listed = {name: {str(x).lower() for x in query.get(name) or []} for name in ("success", "failed", "running")}
        if state in listed["failed"] or state in FAILED and state not in listed["success"] | listed["running"]:
            return {"status": "failed", "error_message": f"{self.label}：{_message(payload, query.get('error'))}"}
        if state in listed["success"] or state in SUCCESS and state not in listed["running"]:
            if not video and query.get("result"):
                video, reason = self._result(query, payload, str(task_id))
                failure = failure or reason
            if not video:
                return {"status": "failed", "error_message":
                        f"{self.label} 显示已完成，但没有给出视频地址：{failure or _message(payload)}"}
            return {"status": "completed", "video_url": video}
        if state in listed["running"] | RUNNING:
            return {"status": "running"}
        return {"status": "failed", "error_message":
                f"{self.label} 返回了不认识的任务状态“{raw_state}”。请在渠道配置的 query 里把它写进 running / success / failed，再点“刷新/恢复”"}

    def _result(self, query: dict[str, Any], payload: Any, task_id: str) -> tuple[str | None, str | None]:
        rule = query["result"]
        url = lookup(payload, rule["url_from"]) if rule.get("url_from") else None
        # The key is only ever sent to the configured platform address.
        if not isinstance(url, str) or not _same_host(url, self.base):
            url = self._url(rule["path"], task_id)
        status, result = self._get(url)
        if status >= 300:
            return None, _message(result)
        return _video_url(first(result, query["video_url"])), _message(result, query.get("error"))

    def extract_video_url(self, data: dict[str, Any]) -> str:
        return check_url(data.get("video_url"), f"{self.label} 返回的视频地址")

    def _download(self, url: str, output: Path) -> None:
        from seedance_submit import _build_https_opener, _is_public_https_url, _read_limited_body
        # Result links may redirect to storage. Each hop is checked, and no key is sent.
        for _ in range(5):
            if not (is_loopback(url) and is_loopback(self.base)) and not _is_public_https_url(url):
                raise ProviderError(f"{self.label} 返回的视频地址不是公网 https 地址")
            try:
                with _build_https_opener().open(Request(url, headers={"User-Agent": USER_AGENT}), timeout=300) as response:
                    data = _read_limited_body(response, 512 * 1024 * 1024)
                break
            except HTTPError as exc:
                target = exc.headers.get("Location") if 300 <= exc.code < 400 else None
                if not target:
                    raise ProviderError(f"视频 download failed（HTTP {exc.code}）") from exc
                url = urljoin(url, target)
        else:
            raise ProviderError("视频 download failed：重定向次数过多")
        if len(data) < 32:
            raise ProviderError("视频 download failed：文件是空的")
        part = output.with_suffix(".part")
        part.write_bytes(data)
        part.replace(output)

    def download_video(self, url: str, output: Path) -> None:
        output.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.download(url, output)
        except (URLError, TimeoutError, OSError) as exc:
            raise ProviderError(f"视频 download failed：{exc}") from exc

    def finish_download(self, output: Path, request: dict[str, Any]) -> None:
        """When the platform only offers longer clips, keep the planned part."""
        wanted = request["duration"]
        if request_duration(self.spec, wanted) == wanted:
            return
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise ProviderError("找不到 FFmpeg，不能裁剪到计划时长；视频已保存")
        trimmed = output.with_name(output.stem + ".trim.mp4")
        done = subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(output), "-t", str(wanted),
                               "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", "-c:a", "aac", str(trimmed)],
                              capture_output=True, text=True, timeout=600)
        if done.returncode:
            trimmed.unlink(missing_ok=True)
            raise ProviderError("裁剪到计划时长失败：" + done.stderr.strip()[-300:])
        trimmed.replace(output)

    def check(self) -> dict[str, str]:
        """Free check: query a task that cannot exist. No task is created."""
        try:
            status, raw = self.http("GET", self._url(self.spec["query"]["path"], str(uuid.uuid4())), self._headers(), None, 20)
        except (URLError, TimeoutError, OSError) as exc:
            return {"status": "网络失败", "detail": str(exc)[:200]}
        payload = _payload(raw)
        text = _message(payload)
        if status in (401, 403) or status < 500 and re.search(
                r"unauthori[sz]ed|authenticat|invalid.{0,12}(?:api.?key|token)|api.?key.{0,20}(?:invalid|incorrect|not exist)",
                text, re.I):
            return {"status": "Key 无效", "detail": text[:200]}
        if status >= 500 or status == 429:
            return {"status": "平台暂时不可用", "detail": f"HTTP {status}"}
        return {"status": "连得上，Key 没有被拒绝", "detail": f"HTTP {status}"}


def _video_url(value: Any) -> str | None:
    if isinstance(value, list):
        value = value[0] if value else None
    if isinstance(value, dict):
        value = value.get("url")
    return value.strip() if isinstance(value, str) and value.strip() else None


# ---------- local media ----------

def _mime(path: Path) -> str:
    known = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".mp4": "video/mp4", ".mov": "video/quicktime",
             ".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4"}
    return known.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"


def media_kind(path: Path) -> str:
    kind = _mime(path).split("/")[0]
    return kind if kind in MEDIA_FIELDS else "image"


def s3_sign(method: str, storage: dict[str, str], access: str, secret: str, name: str, *, now: datetime.datetime,
            expires: int) -> str:
    """Presigned URL (AWS Signature V4) for S3, R2, OSS, TOS, COS, MinIO and similar."""
    endpoint = urlparse(storage["endpoint"])
    host, path = endpoint.netloc, "/" + quote(name, safe="/-_.~")
    if storage.get("addressing") == "path":
        path = "/" + storage["bucket"] + path
    else:
        host = storage["bucket"] + "." + host
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    scope = f"{stamp[:8]}/{storage['region']}/s3/aws4_request"
    query = {"X-Amz-Algorithm": "AWS4-HMAC-SHA256", "X-Amz-Credential": f"{access}/{scope}", "X-Amz-Date": stamp,
             "X-Amz-Expires": str(expires), "X-Amz-SignedHeaders": "host"}
    canonical_query = urlencode(sorted(query.items()), quote_via=quote, safe="-_.~")
    canonical = "\n".join([method, path, canonical_query, f"host:{host}\n", "host", "UNSIGNED-PAYLOAD"])
    to_sign = "\n".join(["AWS4-HMAC-SHA256", stamp, scope, hashlib.sha256(canonical.encode()).hexdigest()])
    key = ("AWS4" + secret).encode()
    for part in (stamp[:8], storage["region"], "s3", "aws4_request"):
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    signature = hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()
    return f"{endpoint.scheme}://{host}{path}?{canonical_query}&X-Amz-Signature={signature}"


class ProviderUploader:
    """Turn an approved local file into something the platform can read."""

    def __init__(self, spec: dict[str, Any], key: str, secrets: dict[str, str], *, http: Callable = _http):
        self.spec, self.key, self.secrets, self.http = spec, key, secrets, http

    def upload(self, path: Path) -> dict[str, Any]:
        path = Path(path)
        mode = route_media(self.spec, media_kind(path))
        # Inline files are read again at submission, so only uploaded clips can be a temporary copy.
        if media_kind(path) == "video" and self.spec["media"].get("video_max_pixels") and mode not in ("data_uri", "base64"):
            with tempfile.TemporaryDirectory() as folder:
                return self._deliver(self._fit(path, Path(folder)), mode)
        return self._deliver(path, mode)

    def _fit(self, path: Path, folder: Path) -> Path:
        """Shrink a reference clip that is larger than the platform accepts; never enlarge."""
        probe = subprocess.run([shutil.which("ffprobe") or "ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                "stream=width,height", "-of", "csv=p=0", str(path)], capture_output=True, text=True, timeout=60)
        try:
            width, height = (int(x) for x in probe.stdout.strip().split(",")[:2])
        except ValueError:
            raise ProviderError("读不出参考视频的尺寸，没有上传（没有费用）") from None
        limit = self.spec["media"]["video_max_pixels"]
        if width * height <= limit:
            return path
        scale = (limit / (width * height)) ** 0.5
        size = f"{int(width * scale) // 2 * 2}:{int(height * scale) // 2 * 2}"
        out = folder / "clip.mp4"
        done = subprocess.run([shutil.which("ffmpeg") or "ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(path), "-vf",
                               "scale=" + size, "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "copy",
                               "-movflags", "+faststart", str(out)], capture_output=True, text=True, timeout=600)
        if done.returncode:
            raise ProviderError("缩小参考视频失败，没有上传（没有费用）：" + done.stderr.strip()[-200:])
        return out

    def _deliver(self, path: Path, mode: str | None) -> dict[str, Any]:
        if mode is None:
            raise ProviderError("这类素材需要公网链接，请在设置里填写对象存储（没有费用）")
        if mode in ("data_uri", "base64"):
            raw = path.read_bytes()
            if len(raw) > MAX_INLINE:
                raise ProviderError(f"{path.name} 太大，不能直接随请求发送；请在设置里填写对象存储")
            return {"url": f"{INLINE_PREFIX}{hashlib.sha256(raw).hexdigest()}:{path}"}
        url = getattr(self, "_" + mode)(path)
        return {"url": check_url(url, "上传后得到的素材地址")}

    def _send(self, method: str, url: str, headers: dict[str, str], body: bytes) -> Any:
        try:
            status, raw = self.http(method, url, headers, body, 600)
        except (URLError, TimeoutError, OSError) as exc:
            raise ProviderError(f"参考素材上传失败：{exc}（还没创建任务，没有费用）") from exc
        if status >= 300:
            detail = raw.decode("utf-8", "replace")
            reason = _message(_json(raw)) if _json(raw) else re.sub(r"<[^>]+>", " ", detail)[:300]
            raise ProviderError(f"参考素材上传失败（HTTP {status}）：{reason}（还没创建任务，没有费用）")
        return _json(raw)

    def _s3(self, path: Path) -> str:
        storage = self.spec["storage"]
        access, secret = self.secrets.get("S3_ACCESS_KEY_ID", ""), self.secrets.get("S3_SECRET_ACCESS_KEY", "")
        if not access or not secret:
            raise ProviderError("对象存储的 Access Key 没填完整")
        name = f"viral-replica/{uuid.uuid4().hex}{path.suffix.lower()}"
        now = datetime.datetime.now(datetime.timezone.utc)
        self._send("PUT", s3_sign("PUT", storage, access, secret, name, now=now, expires=3600),
                   {"Content-Type": _mime(path)}, path.read_bytes())
        return s3_sign("GET", storage, access, secret, name, now=now, expires=86400)

    def _headers(self, rule: dict[str, Any]) -> dict[str, str]:
        return {k: v.replace("{key}", self.key) for k, v in (rule.get("headers") or self.spec["headers"]).items()}

    def _signed_put(self, path: Path) -> str:
        """Ask for an upload address, then PUT the bytes there without the key."""
        rule = self.spec["upload"]
        body = json.dumps({"content_type": _mime(path), "file_name": uuid.uuid4().hex + path.suffix.lower()}).encode()
        ticket = self._send("POST", rule["url"], {**self._headers(rule), "Content-Type": "application/json"}, body)
        target, url = first(ticket, rule["upload_url"]), first(ticket, rule["file_url"])
        if not target or not url:
            raise ProviderError("参考素材上传失败：平台没有返回上传地址（没有费用）")
        self._send("PUT", check_url(target, "上传地址"), {"Content-Type": _mime(path)}, path.read_bytes())
        return url

    def _viraltok(self, path: Path) -> str:
        """Host files through the user's own ViralTok account when the platform only reads public links."""
        from jimmy_file_upload import JimmyFileUploader
        key = self.secrets.get("JIMMY_API_KEY", "")
        if not key:
            raise ProviderError("素材要经三方渠道（ViralTok）中转，但它的 Key 没填（没有费用）")
        try:
            return JimmyFileUploader(key).upload(path)["url"]
        except (RuntimeError, ValueError, KeyError) as exc:
            raise ProviderError(f"经三方渠道中转素材失败：{exc}（还没创建任务，没有费用）") from exc

    def _multipart(self, path: Path) -> str:
        rule = self.spec["upload"]
        boundary = "vrw" + uuid.uuid4().hex
        parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
                 for k, v in (rule.get("fields") or {}).items()]
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{rule.get("field", "file")}"; '
                     f'filename="{uuid.uuid4().hex}{path.suffix.lower()}"\r\nContent-Type: {_mime(path)}\r\n\r\n'.encode())
        body = b"".join(parts) + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
        payload = self._send("POST", rule["url"], {**self._headers(rule),
                             "Content-Type": f"multipart/form-data; boundary={boundary}"}, body)
        url = first(payload, rule["file_url"])
        if not isinstance(url, str):
            raise ProviderError(f"参考素材上传失败：返回里找不到文件地址（按 {rule['file_url']} 查找，没有费用）")
        return url


def route_media(spec: dict[str, Any], kind: str) -> str | None:
    """How this kind of file is sent; None means a public link is needed and nothing can make one."""
    if spec.get("storage"):
        return "s3"
    if spec.get("upload"):
        return spec["upload"]["kind"]
    mode = spec["media"].get(kind)
    return mode if mode in ("data_uri", "base64") else None


def load(path: Path, env: dict[str, str]) -> tuple[dict[str, Any], str]:
    spec = json.loads(Path(path).read_text(encoding="utf-8"))
    if spec.get("schema_version") != SCHEMA:
        raise ConfigError("渠道配置文件格式不正确")
    key = env.get(spec["key_env"], "")
    if not key:
        raise ConfigError(f"还没填 {spec['label']} 的 Key")
    return spec, key
