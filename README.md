# OpenBachelorS (Progression Fork)

OpenBachelor Server. For PvZ Online.

本仓库 `dev` 分支是基于上游 [`pfyy/OpenBachelorS`](https://github.com/pfyy/OpenBachelorS) 的本地离线养成向魔改分支，仅用于个人本地学习研究与调试。

This project is a game server only.

## 关联项目

- **上游服务端原项目**：[`pfyy/OpenBachelorS`](https://github.com/pfyy/OpenBachelorS)
- **客户端启动器**：[`pfyy/OpenBachelorC`](https://github.com/pfyy/OpenBachelorC)
- **配套桌面控制台**：[`SonSp/ArkTools`](https://github.com/SonSp/ArkTools)（使用本仓库 `dev` 分支自带的本机回环 `/admin/*` 接口）
- **肉鸽补丁来源**：[`DDD27433/openbachelors-roguelike`](https://github.com/DDD27433/openbachelors-roguelike)（⚠️ 当前尚未修复，选人阶段会触发 500 报错，待修复）

## `dev` 分支主要改动

- **完整养成闭环**：角色升级、进阶、技能等级、潜能提升、模组解锁与升级（`src/openbachelors/progression/char_build.py`）。
- **抽卡与记录**：补齐 455 个历届与当期卡池数据及限定保底配置（`data/gacha_data.json`），支持真实扣费/混合扣费、新角色入库、重复转信物与凭证，以及无上限 `gacha_history.jsonl` 与网页版记录视图 `GET /gacha/history/view`。
- **模拟直充与商店**：新增 `src/openbachelors/progression/shop_pay.py` 与 `client_addons/pay_hook.js`，支持直充档位与首充双倍、月卡/礼包购买与一次性礼包隐藏、全量时装购买、6 分区凭证商店（`data/cert_shop/`）及多余信物分解。
- **推图开荒与日常循环**：支持理智自然恢复/扣减/购买、关卡掉落与解锁（`quest.py`）、04:00 跨日签到与月卡配给（`daily.py`）、公招随机词条刷新，以及日常/周常/主线任务追踪与领取（`mission.py`）。
- **本机回环管理接口**：新增仅限 `127.0.0.1` 访问的 `/admin/*` 接口（`admin_api.py`），供 `ArkTools` 调用（资源与物品发放、角色编辑、时装筛选、抽卡统计、版本 `faketime` 热切换与卡池 UP 热更新）。
- **离线存档转换脚本**：新增 `tools/import_skland.py`（JSON 转私服存档）与 `tools/sync_gacha_data.py`（同步卡池表，可选通过 `--csv` 或 `OPENBACHELORS_POOL_CSV` 指定外部卡池汇总 CSV）。

## 已知未完善项（Known Limitations）

1. **集成战略（肉鸽）尚未修复**：已合入增强补丁，但目前在选人阶段会触发服务端 `500` 报错并断开连接，暂不可游玩（待后续修复）。
2. 主界面左上角「限时任务进行中」白块入口无法点击（初始状态即存在）。
3. 凭证交易所「寻访数据契约」商店未上架商品，且限定卡池抽卡暂未发放数据契约代币。
4. 组合包商店卡片结构与图片未完全还原分组展示（仅影响展示，不影响购买结算）。
5. 剿灭作战入口显示前置通关锁定提示，暂无法进入。
6. 基建数值产算与训练室专精、信用商店、家具商店暂未完善。

## 使用说明

### 1. 安装依赖

1. 安装 Python 3.12 并确保 `py -3.12` / `python.exe` 可用。
2. 运行 `setup.cmd`。

### 2. 启动服务端

- 运行 `start-dev-py312.cmd`（或使用 `ArkTools` 一键启动）。

### 3. 启动客户端与控制台

- 客户端启动器：使用 [`pfyy/OpenBachelorC`](https://github.com/pfyy/OpenBachelorC)。
- 桌面控制台：使用 [`SonSp/ArkTools`](https://github.com/SonSp/ArkTools)（首次运行时将服务端目录指向本仓库根目录即可）。
