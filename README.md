# AutoBJCE 京网院学习助手

AutoBJCE 是一款 Windows 桌面工具，使用 Python、Tk 和 Playwright 打开北京干部网络学院的课程。你可以按年度学时目标学习，也可以指定已加入的班级或专题。

[下载最新版 Windows x64 便携版](https://github.com/waynegeng/AutoBJCE/releases/latest) · [查看发布记录](https://github.com/waynegeng/AutoBJCE/releases)

## 使用和升级

1. 下载 `AutoBJCE-3.2.4-Windows-x64-Portable.zip`，完整解压到一个可写的目录。
2. 双击解压后的 `AutoBJCE/AutoBJCE.exe` 即可使用，无需安装或管理员权限。确认窗口底部显示 `v3.2.4`。
3. 从「刷课账号」中选择账号。首次使用或会话过期时，请在程序打开的浏览器里自行登录。验证码和扫码都由本人完成。

程序的配置及账号资料保存在 EXE 同级目录，请保留整个 `AutoBJCE` 文件夹。以后升级时，先退出程序，再将新版 ZIP 解压到原 `AutoBJCE` 文件夹的上一级目录，覆盖同名文件即可保留原有资料。若从旧的安装版迁移，先退出旧程序，再从原程序目录（通常为 `%LOCALAPPDATA%\Programs\AutoBJCE`，也可通过旧快捷方式查找）复制 `config.json`、`.env` 和 `userdata` 到新便携版的 EXE 同级目录（存在才复制）。再次登录可能仍需扫码。自定义资料目录请按原配置迁移。

本版面向 Windows 7 SP1 至 Windows 11 x64。请优先使用仍受支持的系统和浏览器。兼容构建保留旧运行时，在 Windows Server 上检查依赖、解压启动和升级流程。各版本 Windows 和老版浏览器的实际兼容性仍取决于本机环境。

还需要能访问 `bjce.bjdj.gov.cn` 的 Chromium 浏览器，如 Chrome、Edge 或 Brave。便携版已包含 Python 运行时及自动化驱动，浏览器由用户自行安装。

## 选择学习方式

| 要做的事 | 填写内容 | 点击 |
| --- | --- | --- |
| 打开已加入班级的「自学课程」 | 班级详情页完整链接，地址中含 `#/class/class-detail?classID=…` | 刷此专题 |
| 学习一个专题 | 专题课程列表完整链接，地址中含 `#/course/courseResources?…&id=…` | 刷此专题 |
| 按年度学时目标学习 | 必修和选修的年度目标总学时，跳过的类别填 0 | 开始刷课 |

### 自学课程

把浏览器地址栏中的班级详情链接复制到「专题或班级链接」。请使用 HTTPS 链接，无需复制单节播放器地址或临时票据。

程序会等班级资料加载完再点「自学课程」。如果网站切回「班级简介」，程序会重新选择课程标签。出现「已读取本页 … 门自学课程」表示已看到课程列表。程序跳过进度达到 100% 的课程及不可用的按钮，通过网页自己的「开始学习」或「继续学习」打开播放器，并在翻页后核对课程列表。

### 指定专题

程序选择「全部课程」，读取浏览器收到的当前专题列表。已通过、进度达到 100% 或本轮已经播放过的课程会被跳过。当前页没有可用课程时继续翻页。

可以给班级和专题填写「专题运行上限（小时）」。留空不限时，`1.5` 表示 90 分钟，允许范围为 1 秒到 168 小时。计时从登录完成、进入专题任务后开始，包含打开列表和换课的时间。到达上限或没有可继续的课程时结束。

### 年度目标

「开始刷课」始终使用内置的必修专题「政治理论」和选修专题「综合素质」。已经填写的自定义链接及其时限只在点击「刷此专题」时生效。每次播放后程序回到首页重新读取学时。两类都达标，或剩余目标下没有可继续的新课程时停止。

**播放结束、运行时间和网站认定的学时是三个不同的概念。** 正式学时、审核状态和班级完成门数以京网院记录为准。遇到需要本人确认的提示，请在浏览器里处理。

### 播放中的定时操作和自动续播

从 3.2.3 起，两项功能默认同时开启，无需配置。

- **定时操作**。同一课程的各集共用计时器，每 20 分钟检查一次。视频正在播放、进度正常且画面无遮挡时，程序会在视频内轻移鼠标并小幅来回滚动，不点击画面。遇到缓冲、弹窗或即将换集等情况会暂缓操作，错过的次数不会累积补做。
- **自动续播**。即使定时操作失败，程序仍会检查播放器。网页提示「自动停止播放」且视频确实暂停时，程序会尝试点击左下角或中央的播放按钮，每次自动暂停最多尝试 3 次。只有视频时间继续前进，日志才会显示「已恢复播放」。

手动暂停后，请自行点击播放继续。出现需要本人确认的提示时，请先在网页上处理。连续 3 分钟没有进度时，本轮任务结束，仍打开的页面会保留。可先查看网页记录，再决定是否重启任务。

## 遇到问题时

| 运行日志或现象 | 处理方式 |
| --- | --- |
| 一直显示「正在加载班级资料」 | 确认浏览器能显示本班名称和简介，检查网络后重试。 |
| 列表为空，或课程未开放 | 核对当前账号是否已加入班级、班级是否开课或结班。 |
| HTTP 401 或 403 | 检查登录状态或访问权限。需要更换账号时先停止当前任务。 |
| 已读到列表但没有播放器 | 检查浏览器的弹窗提示和网页中的提示信息。 |
| 出现「自动停止播放」 | 查看日志是否显示「已恢复播放」。若未恢复，请检查弹窗，或手动点击当前播放器左下角的播放键。 |
| 播放器关闭、报错或连续 3 分钟没有进展 | 程序会停止，保留仍打开的页面供检查。中断不会被记为播放成功。 |
| 一般专题或首页出现临时网络异常 | 程序会提示并在 3 分钟后刷新重试。等待期间可点「停止」。 |
| 找不到浏览器，或提示 `Connection closed while reading from the driver` | 确认已完整解压新版，浏览器可正常启动。在下拉框中选择本机浏览器或在配置中指定路径。 |

反馈问题时请提供窗口底部的版本号和脱敏后的日志。请遮住姓名、账号、个人目录、二维码及网址中的票据，不要上传 `userdata`、Cookie 或登录快照。

## 账号与本地数据

程序提供 6 个独立槽位。每行按钮根据当前状态显示「去登录」「登录 · 换账号」「退出登录」或「重新登录」。不同账号建议使用不同槽位。等待扫码时可点「取消登录」，任务运行期间可点「停止」。

退出登录会保留本地快照，方便下次尝试恢复。快照失效、身份无法确认或网站要求重新认证时，需要再次扫码。多人共用电脑时请注意保护本地账户及程序目录。

| 文件或目录 | 用途 |
| --- | --- |
| `config.json` | EXE 同目录下的配置，保存目标、专题链接、时限及浏览器选项 |
| `.env` | GUI 生成的旧版兼容配置，不包含密码和专题链接 |
| `userdata/profiles/account-N/` | 各槽位独立的浏览器资料 |
| `profile.json` | 各槽位的账号摘要及最近使用的账号 |
| `auth_state.*.json` | 各账号的登录快照，部分文件名使用登录标识的摘要 |

### 配置示例

```json
{
  "users": [
    {"name": "账号1", "id": "account-1"},
    {"name": "账号2", "id": "account-2"},
    {"name": "账号3", "id": "account-3"},
    {"name": "账号4", "id": "account-4"},
    {"name": "账号5", "id": "account-5"},
    {"name": "账号6", "id": "account-6"}
  ],
  "mandatory_target": 30,
  "optional_target": 20,
  "custom_topic_url": "",
  "custom_topic_hours": null,
  "browser": "auto",
  "user_data_dir": "userdata\\profiles"
}
```

旧版配置可以继续使用。槽位编号由程序维护。旧账号标签会保留，旧版密码字段会被丢弃。专题链接只保存打开列表所需的参数。请不要在配置中填写密码。

浏览器选项默认使用 `auto`。可以指定 Playwright 通道名，如 `chrome`、`chrome-beta`、`chrome-dev`、`msedge`、`msedge-beta`、`msedge-dev`，也可以填写本机浏览器的可执行文件绝对路径。手动编辑 JSON 时请将反斜杠写成 `\\`。程序会记录最终启动的浏览器，首选浏览器启动失败时会尝试其他候选。

## 从源码运行和测试

日常开发使用 Python 3.11 和本机 Chromium 浏览器。在项目根目录运行以下 PowerShell 命令。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe gui.py
```

设置 `BJCE_TEST_CHROMIUM` 指向浏览器可执行文件，即可运行包括浏览器回归测试在内的完整套件。省略该变量时会跳过浏览器用例。测试使用本地模拟网页和数据，无需京网院账号。

```powershell
$env:BJCE_TEST_CHROMIUM = 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## 构建 Windows 便携版

统一兼容版使用 Windows x64、Python 3.8.10 和 `requirements-windows.txt`。请在独立的构建环境中运行。

```powershell
python -m pip install -r requirements-windows.txt
python -m PyInstaller build.spec --distpath dist --workpath build_work --noconfirm
python package_windows.py
```

主程序位于 `dist/AutoBJCE/AutoBJCE.exe`，便携 ZIP 和 `SHA256SUMS.txt` 输出到 `dist/`。正式发布使用 GitHub Actions 构建。

### 主要源码

- `gui.py`、`app_config.py` 负责界面、配置及账号状态。
- `login.py`、`browser_launcher.py` 负责登录、账号隔离及浏览器启动。
- `Shuake.py` 控制任务、课程窗口和运行时限。
- `playback.py` 观察播放进度，跨集安排鼠标和滚轮操作，处理自动暂停并确认续播。
- `class_topic.py` 处理班级资料加载、标签切换、列表读取和翻页。
- `custom_topic.py` 验证专题、班级和播放器链接。
- `getcourseid.py` 读取网页加载的专题数据，核对当前页和课程标题。
- `build.spec`、`package_windows.py`、`.github/workflows/build-windows.yml` 负责便携版打包和验证。

本项目用于个人学习与技术交流，请遵守平台使用规则及相关法律法规。

## 许可证

本项目沿用 [GNU GPL 第 3 版](LICENSE)。其他贡献的权利归各自作者所有，贡献记录见 [Git 历史](https://github.com/waynegeng/AutoBJCE/commits/main/)。第三方依赖适用各自的许可。

waynegeng 对自己享有著作权的原创部分另行授予 [MIT 许可](licenses/waynegeng-MIT.txt)，可按该许可单独复用。例如配置管理、图形界面、Windows 打包脚本和测试中的原创代码。原有课程脚本及测试视频不在此授权范围内。项目整体仍适用 GPL-3.0。
