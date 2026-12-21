"""Video channels: ready-made platform descriptions plus one the user can describe.

Adding a platform means adding data here. The request/response work happens in
engine/skills/jimmy-video-generator/scripts/video_provider.py. ViralTok keeps its
original client and is not listed: its channel name stays ``third_party``.
"""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
from pathlib import Path

_ENGINE = Path(__file__).resolve().parents[1] / "engine/skills/jimmy-video-generator/scripts/video_provider.py"
_spec = importlib.util.spec_from_file_location("vrw_video_provider", _ENGINE)
engine = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(engine)

BEARER = {"Authorization": "Bearer {key}"}
SECONDS = list(range(4, 16))
# Seedance on Ark/BytePlus and MiniMax V2 share this content list.
_CONTENT = [{"type": "text", "text": "{prompt}"},
            {"$each": "images", "item": {"type": "image_url", "image_url": {"url": "{url}"}, "role": "reference_image"}},
            {"$each": "videos", "item": {"type": "video_url", "video_url": {"url": "{url}"}, "role": "reference_video"}},
            {"$each": "audios", "item": {"type": "audio_url", "audio_url": {"url": "{url}"}, "role": "reference_audio"}}]

PRESETS = {
    "fal": {
        "label": "fal", "base_url": "https://queue.fal.run", "model": "bytedance/seedance-2.0/reference-to-video",
        "resolution": "720p",
        "hint": "一个 Key 用很多家模型。模型填 fal 页面上的 Model ID；预设的请求格式按 Seedance 参考生视频写，换成参数名不同的模型请用“自定义”。素材自动传到 fal，不用填对象存储。",
        "protocol": {
            "headers": {"Authorization": "Key {key}"},
            "create": {"path": "/{model}", "task_id": "request_id", "body": {
                "prompt": "{prompt}", "image_urls": "{images}", "video_urls": "{videos}", "audio_urls": "{audios}",
                "duration": "{duration:str}", "aspect_ratio": "{ratio}", "resolution": "{resolution}", "generate_audio": True}},
            "query": {"path": "/{model_app}/requests/{task_id}/status", "status": "status", "video_url": ["video.url"],
                      "error": ["error", "detail.0.msg"],
                      "result": {"url_from": "response_url", "path": "/{model_app}/requests/{task_id}/response"}},
            "upload": {"kind": "signed_put", "url": "https://rest.fal.ai/storage/upload/initiate?storage_type=fal-cdn-v3",
                       "upload_url": "upload_url", "file_url": "file_url"},
            "media": {"video_max_pixels": 921600},
            "limits": {"durations": SECONDS, "max_images": 4, "video": True, "audio": True},
            "prompt_tokens": {"image": "@Image{n}", "video": "@Video{n}", "audio": "@Audio{n}"}}},
    "ark": {
        "label": "Seedance 官方", "base_url": "https://ark.ap-southeast.bytepluses.com/api/v3",
        "model": "dreamina-seedance-2-0-260128", "resolution": "720p",
        "hint": "默认是海外站 BytePlus。国内火山方舟把地址改成 https://ark.cn-beijing.volces.com/api/v3，模型改成 doubao-seedance-2-0-260128。官方不接受直接上传真人脸的参考图或视频。带原片视频时要填对象存储。",
        "protocol": {
            "headers": BEARER,
            "create": {"path": "/contents/generations/tasks", "task_id": "id", "body": {
                "model": "{model}", "content": _CONTENT, "ratio": "{ratio}", "duration": "{duration}",
                "resolution": "{resolution}", "generate_audio": True, "watermark": False}},
            "query": {"path": "/contents/generations/tasks/{task_id}", "status": "status",
                      "video_url": ["content.video_url"], "error": ["error.message"]},
            "media": {"image": "data_uri", "audio": "data_uri", "video_max_pixels": 921600},
            "limits": {"durations": SECONDS, "max_images": 4, "video": True, "audio": True}}},
    "kling": {
        "label": "可灵官方", "base_url": "https://api-singapore.klingai.com", "model": "kling-4.0", "resolution": "720p",
        "hint": "可灵 4.0 全能参考（Omni）接口。带原片视频时要填对象存储。不支持参考音频。",
        "protocol": {
            "headers": BEARER, "ok": {"path": "code", "values": [0]},
            "create": {"path": "/omni-video/{model}", "task_id": "data.id", "body": {
                "contents": [{"type": "prompt", "text": "{prompt}"},
                             {"$each": "images", "item": {"type": "refer_image", "url": "{url}", "id": "image_{n}"}},
                             {"$each": "videos", "item": {"type": "feature_video", "url": "{url}", "id": "video_{n}"}}],
                "settings": {"duration": "{duration}", "aspect_ratio": "{ratio}", "resolution": "{resolution}", "audio": "native"}}},
            "query": {"path": "/tasks?task_ids={task_id}", "status": "data.0.status",
                      "video_url": ["data.0.outputs[type=video].url"], "error": ["data.0.message"]},
            "media": {"image": "base64"},
            "limits": {"durations": SECONDS, "max_images": 4, "video": True, "audio": False},
            "prompt_tokens": {"image": "@image_{n}", "video": "@video_{n}"}}},
    "minimax": {
        "label": "MiniMax 官方", "base_url": "https://api.minimax.io", "model": "MiniMax-H3", "resolution": "768P",
        "hint": "海螺 H3 参考生视频接口。素材直接随请求发送，不用填对象存储。",
        "protocol": {
            "headers": BEARER,
            "create": {"path": "/v2/video_generation", "task_id": "task_id", "body": {
                "model": "{model}", "content": _CONTENT, "ratio": "{ratio}", "duration": "{duration}", "resolution": "{resolution}"}},
            "query": {"path": "/v2/query/video_generation/{task_id}", "status": "task.status",
                      "video_url": ["task.content.url"], "error": ["task.error.message", "error.message"]},
            "media": {"image": "data_uri", "video": "data_uri", "audio": "data_uri"},
            "limits": {"durations": SECONDS, "max_images": 4, "video": True, "audio": True},
            "prompt_tokens": {"image": "reference image {n}", "video": "reference video {n}", "audio": "reference audio {n}"}}},
    "video_custom": {
        "label": "自定义平台", "base_url": "", "model": "", "resolution": "720p",
        "hint": "任何“提交任务 → 查询进度 → 拿视频地址”的接口都能接，包括中转站。接口说明的写法见 README。",
        "protocol": None},
}

# Shown as the starting point in Settings; the field names must match the platform's documentation.
EXAMPLE = {
    "label": "我的平台",
    "headers": {"Authorization": "Bearer {key}"},
    "create": {"path": "/v1/video/generations", "task_id": ["task_id", "id", "data.task_id"], "body": {
        "model": "{model}", "prompt": "{prompt}", "duration": "{duration}", "aspect_ratio": "{ratio}",
        "resolution": "{resolution}", "images": "{images}", "videos": "{videos}"}},
    "query": {"path": "/v1/video/generations/{task_id}", "status": ["status", "data.status"],
              "video_url": ["video_url", "url", "data.video_url", "data.url"], "error": ["error.message", "message"]},
    "media": {"image": "data_uri"},
    "limits": {"durations": [5, 10], "max_images": 4, "video": False, "audio": False},
}

DEFAULTS = {}
for _name, _preset in PRESETS.items():
    _prefix = _name.upper()
    DEFAULTS.update({_prefix + "_API_KEY": "", _prefix + "_BASE_URL": _preset["base_url"],
                     _prefix + "_MODEL": _preset["model"], _prefix + "_RESOLUTION": _preset["resolution"]})
DEFAULTS.update({"VIDEO_CUSTOM_SPEC": "", "S3_ENDPOINT": "", "S3_REGION": "", "S3_BUCKET": "", "S3_ADDRESSING": "virtual",
                 "S3_ACCESS_KEY_ID": "", "S3_SECRET_ACCESS_KEY": ""})
SECRET_KEYS = {name.upper() + "_API_KEY" for name in PRESETS} | {"S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY"}


def _need(value, kind, where):
    if not isinstance(value, kind) or not value:
        raise ValueError(f"自定义接口说明缺少 {where}，或格式不对")
    return value


def _paths(value, where):
    if isinstance(value, str) and value or isinstance(value, list) and value and all(isinstance(x, str) and x for x in value):
        return value
    raise ValueError(f"自定义接口说明的 {where} 要写字段路径，例如 \"data.task_id\"")


def _headers(value, where):
    if any(not isinstance(k, str) or not isinstance(v, str) or "\n" in k + v or "\r" in k + v for k, v in value.items()):
        raise ValueError(f"自定义接口说明的 {where} 不正确")
    return value


def parse_custom(text: str) -> dict:
    """Validate the user's description and fill in defaults. Nothing is executed."""
    try:
        data = json.loads(text)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"自定义接口说明不是正确的 JSON：{exc}") from None
    _need(data, dict, "内容")
    unknown = set(data) - {"label", "headers", "ok", "create", "query", "upload", "media", "limits", "prompt_tokens"}
    if unknown:
        raise ValueError("自定义接口说明里有不认识的字段：" + "、".join(sorted(unknown)))
    create, query = _need(data.get("create"), dict, "create"), _need(data.get("query"), dict, "query")
    for name, part in (("create", create), ("query", query)):
        if not _need(part.get("path"), str, name + ".path").startswith("/"):
            raise ValueError(f"自定义接口说明的 {name}.path 要以 / 开头，完整地址写在 Base URL 里")
    if "{task_id}" not in query["path"]:
        raise ValueError("自定义接口说明的 query.path 里要有 {task_id}")
    if create.get("method", "POST") not in {"POST", "PUT"}:
        raise ValueError("自定义接口说明的 create.method 只能是 POST 或 PUT")
    _need(create.get("body"), dict, "create.body")
    engine.check_template(create["body"])
    if "{prompt}" not in json.dumps(create["body"]):
        raise ValueError("自定义接口说明的 create.body 里要有 {prompt}")
    _paths(create.get("task_id"), "create.task_id")
    _paths(query.get("video_url"), "query.video_url")
    for name in ("status", "error"):
        if query.get(name):
            _paths(query[name], "query." + name)
    for name in ("success", "failed", "running"):
        if not isinstance(query.get(name, []), list):
            raise ValueError(f"自定义接口说明的 query.{name} 要写成数组")
    if query.get("result") and not str(_need(query["result"], dict, "query.result").get("path") or "").startswith("/"):
        raise ValueError("自定义接口说明的 query.result.path 要以 / 开头")
    ok = data.get("ok")
    if ok is not None and not (isinstance(ok, dict) and isinstance(ok.get("path"), str) and isinstance(ok.get("values"), list)):
        raise ValueError('自定义接口说明的 ok 要写成 {"path": "code", "values": [0]}')
    upload = data.get("upload")
    if upload is not None:
        if _need(upload, dict, "upload").get("kind") not in {"multipart", "signed_put", "viraltok"}:
            raise ValueError("自定义接口说明的 upload.kind 只能是 multipart、signed_put 或 viraltok")
    if upload is not None and upload["kind"] != "viraltok":
        engine.check_url(upload.get("url"), "upload.url")
        _paths(upload.get("file_url"), "upload.file_url")
        if upload["kind"] == "signed_put":
            _paths(upload.get("upload_url"), "upload.upload_url")
        _headers(_need(upload.get("headers", {"-": "-"}), dict, "upload.headers"), "upload.headers")
    media = data.get("media") or {}
    if not isinstance(media, dict) or any(media.get(k) not in (None, "url", "data_uri", "base64") for k in ("image", "video", "audio")):
        raise ValueError("自定义接口说明的 media 只能写 url、data_uri 或 base64")
    pixels = media.get("video_max_pixels")
    if pixels is not None and (not isinstance(pixels, int) or isinstance(pixels, bool) or pixels < 10000):
        raise ValueError("自定义接口说明的 media.video_max_pixels 要写整数，例如 921600")
    limits = {"durations": SECONDS, "max_images": 4, "video": False, "audio": False, **(data.get("limits") or {})}
    seconds = limits["durations"]
    if (not isinstance(seconds, list) or not seconds
            or any(isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= 60 for n in seconds)):
        raise ValueError("自定义接口说明的 limits.durations 要写平台支持的秒数，例如 [5, 10]")
    if isinstance(limits["max_images"], bool) or not isinstance(limits["max_images"], int) or not 1 <= limits["max_images"] <= 30:
        raise ValueError("自定义接口说明的 limits.max_images 要写 1–30 的整数")
    tokens = data.get("prompt_tokens") or {}
    if not isinstance(tokens, dict) or any(k not in engine.MEDIA_FIELDS or not isinstance(v, str) or "{n}" not in v
                                           for k, v in tokens.items()):
        raise ValueError('自定义接口说明的 prompt_tokens 要写成 {"image": "@Image{n}"} 这样')
    headers = _headers(_need(data.get("headers", BEARER), dict, "headers"), "headers")
    return {**data, "headers": headers, "media": media, "limits": limits}


def normalize(updates: dict) -> None:
    """Check edited settings before they are saved; pasted JSON becomes one line."""
    if str(updates.get("VIDEO_CUSTOM_SPEC") or "").strip():
        parse_custom(updates["VIDEO_CUSTOM_SPEC"])
        updates["VIDEO_CUSTOM_SPEC"] = json.dumps(json.loads(updates["VIDEO_CUSTOM_SPEC"]))
    for name in PRESETS:
        key = name.upper() + "_BASE_URL"
        if str(updates.get(key) or "").strip():
            updates[key] = engine.check_url(str(updates[key]).strip().rstrip("/"), PRESETS[name]["label"] + " 地址")
    if str(updates.get("S3_ENDPOINT") or "").strip():
        updates["S3_ENDPOINT"] = engine.check_url(str(updates["S3_ENDPOINT"]).strip().rstrip("/"), "对象存储地址")
    if updates.get("S3_ADDRESSING") not in (None, "", "virtual", "path"):
        raise ValueError("对象存储的访问方式只能是 virtual 或 path")


def label(channel: str, values: dict | None = None) -> str:
    if channel == "video_custom" and values and values.get("VIDEO_CUSTOM_SPEC"):
        try:
            return str(json.loads(values["VIDEO_CUSTOM_SPEC"]).get("label") or PRESETS[channel]["label"])[:30]
        except (ValueError, AttributeError):
            pass
    return PRESETS[channel]["label"]


def build(channel: str, values: dict, model: str | None = None) -> dict:
    """Freeze everything a run needs except the keys."""
    prefix, preset = channel.upper(), PRESETS[channel]
    name = label(channel, values)
    protocol = preset["protocol"]
    if protocol is None:
        if not values.get("VIDEO_CUSTOM_SPEC"):
            raise ValueError("自定义平台还没填接口说明：点右上角“设置”，在“生视频模型”里填写")
        protocol = parse_custom(values["VIDEO_CUSTOM_SPEC"])
    base, model = values.get(prefix + "_BASE_URL"), model or values.get(prefix + "_MODEL")
    if not base or not model:
        raise ValueError(f"{name} 的地址或模型名还没填：点右上角“设置”，在“生视频模型”里填写")
    spec = {**copy.deepcopy(protocol), "schema_version": engine.SCHEMA, "channel": channel, "label": name,
            "base_url": engine.check_url(base, name + " 地址"), "model": model,
            "resolution": values.get(prefix + "_RESOLUTION") or "", "key_env": prefix + "_API_KEY"}
    if (spec.get("upload") or {}).get("kind") == "viraltok" and not values.get("JIMMY_API_KEY"):
        del spec["upload"]  # preflight then explains that a public link is needed
    storage = {k: values.get("S3_" + k.upper()) for k in ("endpoint", "region", "bucket")}
    if any(storage.values()):
        if not all(storage.values()) or not values.get("S3_ACCESS_KEY_ID") or not values.get("S3_SECRET_ACCESS_KEY"):
            raise ValueError("对象存储没填完整：地址、区域、桶名和两个 Key 都要填；不用的话全部清空")
        spec["storage"] = {**storage, "addressing": values.get("S3_ADDRESSING") or "virtual"}
    return spec


def ready(channel: str, values: dict) -> bool:
    try:
        build(channel, values)
    except ValueError:
        return False
    return bool(values.get(channel.upper() + "_API_KEY"))


def preflight(spec: dict, *, images: int, video: bool, audio: bool, seconds: int) -> list[str]:
    """Refuse what this platform cannot do before anything is uploaded or billed."""
    name, limits, notes = spec["label"], spec["limits"], []
    if images > limits["max_images"]:
        raise ValueError(f"{name} 每次最多 {limits['max_images']} 张参考图，这一段有 {images} 张")
    if video and not limits["video"]:
        raise ValueError(f"{name} 不支持参考视频：把这一段改成“不带原片视频”，或换一个渠道")
    if audio and not limits["audio"]:
        raise ValueError(f"{name} 不支持参考音频：去掉这一段的声线样本，或换一个渠道")
    for kind, used, title in (("image", images, "参考图"), ("video", video, "参考视频"), ("audio", audio, "参考音频")):
        if used and engine.route_media(spec, kind) is None:
            advice = "，或把这一段改成“不带原片视频”" if kind == "video" else ""
            raise ValueError(f"{name} 的{title}必须是公网链接：在设置里填写对象存储{advice}")
    actual = engine.request_duration(spec, seconds)
    if not actual:
        raise ValueError(f"{name} 最长生成 {max(limits['durations'])} 秒，这一段需要 {seconds} 秒")
    if actual != seconds:
        notes.append(f"{name} 没有 {seconds} 秒这一档，会生成 {actual} 秒再裁到 {seconds} 秒，按 {actual} 秒计费")
    return notes


def capabilities(spec: dict) -> dict:
    limits = spec["limits"]
    return {"model": spec["model"], "channel": spec["channel"], "source": "user settings",
            "durations": list(range(1, max(limits["durations"]) + 1)), "ratios": ["16:9", "1:1", "9:16"],
            "prompt_max_chars": 5000, "max_images": limits["max_images"], "max_reference_videos": 1 if limits["video"] else 0,
            "max_reference_audios": 1 if limits["audio"] else 0}


def rewrite(spec: dict, prompt: str, *, images: int, videos: int, audios: int = 0) -> str:
    return engine.rewrite_tokens(prompt, spec.get("prompt_tokens"), {"image": images, "video": videos, "audio": audios})


def digest(spec: dict) -> str:
    return hashlib.sha256(json.dumps(spec, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def billing(spec: dict, seconds: int, reference: float) -> dict:
    actual = engine.request_duration(spec, seconds)
    note = f"输出 {actual}s" + (f" + 参考视频 {round(reference)}s" if reference else "")
    return {"billing_seconds": actual, "billing_note": f"{note}；单价以 {spec['label']} 账户为准，带参考视频时单价可能不同"}
