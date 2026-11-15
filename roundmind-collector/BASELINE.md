# RoundMind Windows 验收基线

- 当前包对应的应用源码提交 `455b3f0bc9bf2bca4df3870baf74aa432901eb7c`。原始基线提交 `6f978f3022ebf871c9d224c97d40c8f1f260fd8a`，采用本地项目署名。
- 唯一验收入口为工作区根目录的 `Open-RoundMind.cmd`，指向 `dist-inferno-library/RoundMind.exe`。
- EXE SHA-256 `012f73b72575828e6b77031b2d101a67ab3d45d6254e34aa06c2c077ab5567ac`。
- 解析器 demoparser2 0.42.1，分析模型 v4，回放缓存 v1。
- 地图资源版本 2000939，补丁 1.41.9.4。素材、原始录像、缓存及打包输出留在本机，不纳入源码提交。
- 桌面默认缓存 `%LOCALAPPDATA%\RoundMind\analysis`。服务器回传工具与桌面端沿用 `ROUNDMIND_CACHE`，未设置时共用默认目录。

## 验收记录（2026-11-15）

- 双地图空缓存回归 52 项通过。原始 Inferno 与服务器存档的 SHA-256 均为 `d38abdf7595cb5714a8a2dea42df9d07ea81cf16f64e39c2e7a65f314d01eb1a`。Mirage 黄金样本为 `demos/test_demo.dem`。
- Windows 包在隔离目录通过本地解析测试。Mirage 生成 9 回合和 10 名选手，Inferno 生成 23 回合和 10 名选手，两场每回合均生成回放。进程使用本地输入，未做拔网后的原生窗口复测。
- 阿里云返回 Mirage 分析和回放。重复提交复用同一缓存，无新增 Demo 归档。回传中断由测试验证旧缓存保留。回传文件从备份目录恢复后，同一比赛通过比赛中心打开，第 1 回合击杀 ID 1 在 2D／3D 均定位到原始 tick 3086。线上数据库整库恢复仍待演练。
- Inferno 点位库可从带真实轨迹的投掷记录保存 A/B 手工标签。同一比赛重新读取后，可取回轨迹并定位原始 tick。A/B 标签测试使用验收标注，正式教学点位的落点和打法仍需人工审核。
- 已确认 [Vitality 对 MOUZ 的 Inferno 比赛记录](https://www.hltv.org/stats/matches/mapstatsid/241448/mouz-vs-vitality)。完整原片与允许本地解析和对照的授权证据尚未入库，职业片段跳转未验收。
