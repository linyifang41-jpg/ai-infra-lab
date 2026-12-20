# 原始实验手册（HTML）

四份按时间顺序编写的原始手册，保留原貌：包含每一步命令、输出解读、通过标准、故障排查与实验日志。它们是 `docs/` 中润色版复盘的一手来源；所有引用数字均可在对应手册与 `results/lab-manual/` 中找到。

| 手册 | 主题 | 时间 |
|---|---|---|
| [RoCE-ConnectX4-ESXi-Lab-Manual-Ubuntu2604.html](RoCE-ConnectX4-ESXi-Lab-Manual-Ubuntu2604.html) | ConnectX-4 Lx 双虚机 RoCE 点对点（Ubuntu 26.04 客机） | 2026-11-19 起 |
| [P40-vGPU-Test-Plan.html](P40-vGPU-Test-Plan.html) | Tesla P40 分时 vGPU 双虚机测试方案（T1–T9 判定标准） | 2026-11-19，11-24 更新 |
| [P40-vGPU-RoCE-Ubuntu2404-Manual.html](P40-vGPU-RoCE-Ubuntu2404-Manual.html) | P40 vGPU + RoCE 实验手册（Ubuntu 24.04 客机，T1–T10 验收） | 2026-11-26 起 |
| [P40-AI-Training-Inference-Lab-Guide.html](P40-AI-Training-Inference-Lab-Guide.html) | P40 双虚机 AI 训练与推理学习手册（阶段 0–2 已实测，阶段 3–5 规划） | 2026-12-12（v0.4） |

说明：手册为自包含 HTML（内联 CSS/SVG），直接用浏览器打开即可；`mkdocs build` 会把它们原样复制到站点 `manuals/` 目录。
