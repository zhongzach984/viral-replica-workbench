# 爆款复刻工作台（可接任意视频平台）

> 本仓库改自 [alyunzhangu/viral-replica-workbench](https://github.com/alyunzhangu/viral-replica-workbench)。改动：生视频不再只能用 ViralTok，可以接 fal、Seedance 官方、可灵、MiniMax，或自己填写任意平台的接口。

把一条带货爆款视频，换成你自己的模特和商品，复刻出一条新视频。整个过程在一个本地网页里完成：哪一步都看得见，哪一格不对就改哪一格，调用付费接口之前都会先让你确认。

```
01 上传对标视频 → 02 拆解对标视频 → 03 选角和商品 → 04 对照和修改 → 05 成片
```

- **拆解在本地跑**：识别台词（faster-whisper / 可选 WhisperX）、切镜头、抽关键帧都在你自己电脑上完成；只有“理解剧情”这一步调用推理模型。
- **先出图，再出视频**：原片分镜和新分镜一格对一格，点一格写一句话只改这一格，拖框可以一次改几格。分镜满意了再生成视频。
- **批量裂变**：把做好的一条当母版，人物选几张、商品选几张，自动组合出一批（一次最多 20 条），有批量看板看每条的进度。
- **数据都在本地**：原片、素材、生成结果都存在本文件夹的 `projects/`；Key 只存在本文件夹的 `console.env`。

## 三步用起来

**1. 下载**：点本页右上角绿色的 **Code → Download ZIP**，解压到任意文件夹；会用 git 的话也可以：

```bash
git clone https://github.com/zhongzach984/viral-replica-workbench.git
```

**2. 双击启动**：macOS 双击 `start.command`，Windows 双击 `start.bat`。

第一次启动会自动安装（约 10 分钟，只装一次）：Python 3.12、依赖、FFmpeg，以及拆解用的本地模型 Whisper medium（约 1.4GB）。全部装进本文件夹的 `runtime/`，不写到系统目录；连不上 Hugging Face 时会自动换国内镜像。装好后浏览器会自动打开 http://127.0.0.1:8765 ，以后再双击就是秒开。

**3. 填 Key**：网页右上角“设置”里填你自己的 Key（见下一节），就能开始复刻。

> macOS 第一次双击如果提示“无法打开，来自身份不明的开发者”：右键 `start.command` → 打开 → 再点“打开”。
> 想手动安装也可以：macOS 终端运行 `./install.sh`，Windows 双击 `install.bat`。国内网络加 `--mirror`（Windows 用 `-Mirror`）；要更准的逐词对齐加 `--whisperx`（Windows 用 `-WhisperX`，另需约 2GB）。

**卸载**：删除整个文件夹即可。

## 配置 Key（新手照着做）

工作台本身免费，但拆解剧情、生图、生视频要调用 AI 模型，需要你自己的 Key（相当于付费账号的钥匙）。Key 只保存在本文件夹的 `console.env` 里，不会上传，也不会进 git。

### 先弄清楚：要填哪个 Key？

| 你的情况 | 要填的 Key | 能做什么 |
| --- | --- | --- |
| **最省事（推荐新手）** | 只填 **三方渠道 Key**（ViralTok） | 拆解、生图、生视频全部能用 |
| 有 OpenAI 账号 | 再填 **官方 OpenAI Key** | 拆解和生图改走 OpenAI 官方 |
| 用别家的视频模型 | fal、Seedance 官方、可灵、MiniMax 或自定义平台的 Key | 生视频改走你选的平台，见[接自己的视频平台](#接自己的视频平台) |
| 用中转 / 其他模型 | OpenAI 兼容中转、DeepSeek、豆包、自定义接口的 Key | 拆解（推理）换成这些；生图可用 OpenAI 兼容中转 |

> 每一类（推理、生图、生视频）至少有一个能用的 Key 就行，三方渠道 Key 不是必填的。

### 第 1 步：拿到三方渠道 Key（ViralTok）

1. 打开注册链接注册并登录：https://api.viraltok.ai/register?invite=rZKGj5bp
2. 登录后进入 **开放平台控制台**，点 **API 密钥** 标签页。
3. 点右边的 **＋ 创建 API 密钥**，创建好后点密钥旁边的复制按钮，复制下来（以 `sk_` 开头）。
4. 同一个页面上方的 **可用余额** 要有余额才能生成，没有的话点 **立即充值**。生成时按次扣费。

> 页面上的 “API 基础地址” `https://api.viraltok.ai/api/open-api/v1` 工作台已经默认填好了，不用改。

### 第 2 步：（可选）拿到官方 OpenAI Key

1. 打开 https://platform.openai.com/api-keys ，登录后点 **Create new secret key**，复制下来（只显示一次）。
2. 在 Billing 里充值，否则调用会失败。

### 第 3 步：填进工作台

1. 双击启动后，点网页右上角 **设置**。

   ![设置页](docs/images/02-settings.png)

2. 在 **生视频模型** 卡片下面的 **三方渠道 Key** 里粘贴你的 ViralTok Key（红框处）。推理、生图、视频都会用它。

   ![三方渠道 Key](docs/images/03-third-party-key.png)

3. （可选）有 OpenAI Key 的话，粘贴到 **推理模型** 卡片下的 **官方 OpenAI Key**。生图默认和推理共用这个 Key，不用再填。

   ![官方 OpenAI Key](docs/images/04-openai-key.png)

4. 点右下角 **保存**。每张卡片下的 **测试连接** 可以检查 Key 能不能用（会产生极少量费用）。

### 用中转或其他模型（可选）

- **OpenAI 兼容中转**：打开设置最下面的 **高级设置（一般不用动）**，把 **官方 Base URL** 从 `https://api.openai.com/v1` 改成你中转的地址（通常以 `/v1` 结尾），再把中转给你的 Key 填到“官方 OpenAI Key”。推理和生图都会走这个地址。

  ![高级设置](docs/images/05-advanced-base-url.png)

- **推理和生图用不同的中转站（或同站不同分组的 Key）**：生图填在“官方”（Base URL 和 Key），推理选“自定义”，填另一个站的 Base URL、模型和 Key。点 **测试连接** 会列出这个 Key 能用哪些模型。
- **DeepSeek / 豆包 / 自定义**：在 **推理模型** 的“用哪个”里选对应渠道，下面会出现它自己的 Key 输入框；地址和模型 ID 在高级设置里改。

### 接自己的视频平台

在设置的 **生视频模型** 里选平台，填 Key，保存，再点 **测试连接**（免费，不会生成视频）。

| 平台 | Key 在哪里拿 | 参考图 | 原片视频 | 参考音频 |
| --- | --- | --- | --- | --- |
| fal | fal.ai → Dashboard → Keys | 自动上传 | 自动上传 | 自动上传 |
| Seedance 官方（BytePlus / 火山方舟） | ModelArk / 方舟控制台 → API Key | 直接发送 | 要填对象存储 | 直接发送 |
| 可灵官方 | 可灵开放平台 → API Key | 直接发送 | 要填对象存储 | 不支持 |
| MiniMax 官方 | platform.minimax.io → API Key | 直接发送 | 直接发送 | 直接发送 |
| 自定义平台 | 你的平台或中转站 | 看平台 | 看平台 | 看平台 |

- **模型、地址、清晰度都能改**。模型名以平台文档为准，平台上新后改这里就行。
- **对象存储**：有些平台只收公网视频链接。填好以后，参考素材会先传到你自己的存储桶，再给平台一个 24 小时有效的私密链接。支持 S3 兼容的服务（AWS S3、Cloudflare R2、阿里云 OSS、火山 TOS 等）。文件不会自动删除，建议给 `viral-replica/` 目录设置自动过期。
- **真人脸**：Seedance 官方接口不接受直接上传真人脸的参考图和视频，具体看它的文档。
- 换平台只影响之后的新预览。已经提交的任务会继续向原来的平台查询。

#### 自定义平台：接口说明怎么写

只要平台是“提交任务 → 查询进度 → 拿视频地址”，就能用一段 JSON 接进来，不用改代码。选 **自定义平台**，点 **填入示例**，再按平台文档改字段名：

```json
{
  "label": "我的平台",
  "headers": {
    "Authorization": "Bearer {key}"
  },
  "create": {
    "path": "/v1/video/generations",
    "task_id": [
      "task_id",
      "id",
      "data.task_id"
    ],
    "body": {
      "model": "{model}",
      "prompt": "{prompt}",
      "duration": "{duration}",
      "aspect_ratio": "{ratio}",
      "resolution": "{resolution}",
      "images": "{images}",
      "videos": "{videos}"
    }
  },
  "query": {
    "path": "/v1/video/generations/{task_id}",
    "status": [
      "status",
      "data.status"
    ],
    "video_url": [
      "video_url",
      "url",
      "data.video_url",
      "data.url"
    ],
    "error": [
      "error.message",
      "message"
    ]
  },
  "media": {
    "image": "data_uri"
  },
  "limits": {
    "durations": [
      5,
      10
    ],
    "max_images": 4,
    "video": false,
    "audio": false
  }
}
```

| 字段 | 作用 |
| --- | --- |
| `headers` | 请求头。Key 写成 `{key}`，真实的 Key 填在 Key 输入框里 |
| `create` | 提交任务：`path` 接在 Base URL 后面，`body` 是请求内容，`task_id` 是返回里任务号的位置 |
| `query` | 查询任务：`path` 里要有 `{task_id}`；`status`、`video_url`、`error` 是返回里对应字段的位置，可以写几个备选 |
| `query.running` / `success` / `failed` | 平台的状态词比较特别时才要写，例如 `"success": ["OK2"]` |
| `query.result` | 完成后还要再请求一次才给视频地址时填，例如 `{"path": "/result/{task_id}"}` |
| `ok` | 平台出错也返回 HTTP 200 时填，例如 `{"path": "code", "values": [0]}` |
| `media` | 每类素材怎么发：`data_uri`、`base64`，或 `url`（只收公网链接，要填对象存储或 `upload`） |
| `media.video_max_pixels` | 平台限制参考视频尺寸时填，例如 `921600`（720×1280），超过会自动缩小 |
| `upload` | 平台自带上传接口时填，例如 `{"kind": "multipart", "url": "https://…/files", "field": "file", "file_url": "data.url"}` |
| `upload` 写 `{"kind": "viraltok"}` | 平台只收公网链接、又没有上传接口时，用你自己的 ViralTok 账号中转素材（要先填三方渠道 Key；素材会传到 ViralTok）。填了对象存储时优先用对象存储 |
| `limits` | 平台支持的秒数、最多几张图、是否支持参考视频和音频。没有对应秒数时，会生成长一档再裁剪 |
| `prompt_tokens` | 平台在提示词里引用素材的写法，例如 `{"image": "@Image{n}", "video": "@Video{n}"}` |

`body` 里可以用：`{model}` `{prompt}` `{duration}` `{duration:str}` `{ratio}` `{resolution}` `{width}` `{height}`，以及 `{images}` `{videos}` `{audios}`（全部链接）、`{image}` `{image2}` `{video}` `{audio}`（单个）。没有素材时，对应字段会自动去掉。每个素材要包成对象时这样写：`[{"$each": "images", "item": {"type": "image", "url": "{url}"}}]`。返回里的位置用点号写，例如 `data.0.url`、`outputs[type=video].url`。

现成的例子：[mai-token 的 sdj 分组](docs/video-platforms/mai-token.json)、[mai-token 的 sdg-2.5 系列](docs/video-platforms/mai-token-sdg-2.5.json)（Base URL 填 `https://api.mai-token.com`，模型填 `sdj-2.0-mini` 等；Key 要属于对应分组）。

不想自己写，可以把平台的接口文档和上面这一节一起发给 AI，让它写出 JSON。

### 填好以后

- 卡片里显示“未填 Key”的选项不能用；填好保存后，这几个字会消失。
- 没填官方 OpenAI Key 时，推理和生图会自动改用三方渠道，不用手动切换。
- 换 Key：直接在原来的框里粘贴新的再保存；框里留空保存不会清掉旧 Key。
- 每次真正花钱（生图、生视频、检查视频）之前，工作台都会先弹出确认，你点了才会调用。

## 常见问题

- **第一次启动很慢 / 卡在下载**：第一次要下载约 2GB（Python、依赖、FFmpeg、Whisper 模型），网络慢时请耐心等。中途失败了，再双击一次启动文件即可，已下载的不会重复下载。国内网络慢可以手动运行 `./install.sh --mirror`（Windows：`install.bat -Mirror`）。
- **网页打不开**：确认启动窗口没有关掉（关掉窗口工作台就停了），然后在浏览器打开 http://127.0.0.1:8765 。
- **提示端口 8765 被占用**：关掉占用的程序，或者重启电脑后再双击启动。
- **生成时报“还没填三方渠道 Key”**：回到设置，按上面第 3 步填好并保存。
- **换了视频平台后生成失败**：看失败原因。写着“没有接受这个任务”的，说明任务没有创建，按提示改好再重新生成预览。
- **数据在哪**：所有项目在本文件夹的 `projects/`，素材库在 `library/`；换电脑时把整个文件夹拷过去即可。

## 致谢和许可

拆解流程（媒体探测、逐词转录、镜头切点、带台词的帧网格）参考了 [Hypit](https://github.com/hypit-ai/hypit) 的做法，`console/kits.py` 中的 Seedance / GPT Image 提示词模板文字取自 Hypit。按 Hypit 许可证的要求，本项目以同样的许可证发布，详见 `LICENSE` 和 `THIRD_PARTY_NOTICES.md`：可以自用、改、再发布，但不能拿去收费分发或做成多租户服务。

## 更新现有安装

**已经是新版（右上角有“软件更新”按钮）**：什么都不用做。每次双击 `start.command`（macOS）或 `start.bat`（Windows），启动前都会自动检查更新，有新版本就自动更新程序代码。检查通常只需几秒，网络不通会跳过，直接打开本地版本；检查最多约 15 秒，下载新版可能稍久。

不想自动更新，可以设置环境变量 `VRC_NO_AUTO_UPDATE=1`。也可以随时点击右上角“软件更新”手动检查。用 `git clone` 安装的目录会跳过自动更新，请用 `git pull` 更新。

**老版本（右上角没有“软件更新”按钮）**：只需覆盖一次，之后就可以自动更新。

1. 关掉工作台和它的启动窗口。
2. 打开 [GitHub 仓库](https://github.com/zhongzach984/viral-replica-workbench)，点击 **Code → Download ZIP**，下载最新 ZIP。
3. 解压 ZIP，打开解压出的文件夹，把**里面的全部文件**拖进原来的工作台安装文件夹（`server.py` 所在的文件夹）。
4. 提示文件重名时，选择“全部替换”。
5. 双击原目录里的 `start.command`（macOS）或 `start.bat`（Windows）启动。

这样覆盖是安全的：GitHub ZIP 里只有程序代码和随附说明，不含你的项目、素材、Key、模型和已安装的运行环境，覆盖不会动这些内容，也不用重新安装。请保留原安装文件夹。
