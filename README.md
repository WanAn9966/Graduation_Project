# 知序 · 基于 Agentic AI 的智能学情分析

教师可以从班级统计定位到一道错题，核对学生原答和评分依据，修订后发布个人反馈。学生可以查看自己的作答、错因和练习建议。

当前版本为 **v0.2 交互原型**，使用 Vue 3、ECharts、Lucide 和 Vite。示例取自一份「描述统计」作业，包含 3 名模拟学生、3 道题、12 条评分记录。分析轨迹使用预设结果回放。模型服务、后端、数据库和真实身份认证尚未接入。

![教师工作台](output/preview/home.png)

## 快速体验

下载并解压仓库，双击打开 [output/preview/index.html](output/preview/index.html)。该文件已内嵌脚本和样式，可以单独复制到本地离线打开。刷新页面会恢复初始数据。

| 页面 | 可以尝试的操作 | 预览 |
| --- | --- | --- |
| 教师工作台 | 直接阅读待复核原答，通过进度格进入任一学生的对应题目 | [桌面](output/preview/home.png) · [手机](output/preview/mobile-home.png) |
| 学情看板 | 按知识点筛选作答矩阵和计数，对照已答得分率与未答分值 | [桌面](output/preview/board.png) · [手机](output/preview/mobile-board.png) |
| 作答复核 | 对照原答和参考答案，修改评分依据、错因与建议 | [桌面](output/preview/review.png) · [手机](output/preview/mobile-review.png) |
| 学生反馈 | 查看已发布版本，比较平均数与中位数的算法，补练未答题 | [桌面](output/preview/student.png) · [手机](output/preview/mobile-student.png) |

## 演示一次教师改分

1. 在工作台找到学生 S02 的第 1 题，点「复核」。
2. 点「修改结果」，选择「采用示例 · 列式正确给 1 分」。在[变更预览](output/preview/adjust.png)核对个人得分从 5 变为 6、班级总分从 18 变为 19，保存修订。
3. 切换到学生视角。此时 S02 仍能看到第 1 版的 5 分，教师的内部修改理由不会显示在反馈中。
4. 返回教师视角，确认剩余项，依次点「确认整稿」和「发布反馈」。在学生视角切换到 S02，个人得分更新为 6 分。

默认第 1 版已发布，第 2 版有两项待复核。头像菜单中的「从首次复核开始」可以体验从首次审核到发布的完整流程。

**统计口径**　初始作业总分为 18/30。已答的 9 个评分点满分合计为 22 分，已答得分率为 18/22，约 81.8%。未答项在作业中计零分，计算已答得分率时排除。某知识点全部未答时显示「证据不足」。

## 本地开发与验证

已在 Node.js 22.20 环境下验证。进入仓库根目录后执行以下命令。

```bash
cd prototype
npm ci
npm test
npm run dev
```

打开终端输出的本地地址。运行 `npm run build` 可重新生成 `output/preview/index.html`，已有截图保持不变。

- [界面源码](prototype/) 包含四个页面、图表和交互样式。
- [评分与复核逻辑](prototype/model.js) 负责得分统计、教师修订、确认和发布。
- [自动化测试](prototype/model.test.js) 检查统计口径、未答处理、复核失效和发布版本隔离。
- [模拟数据](docs/superpowers/specs/examples/descriptive-statistics/) 包含作业清单、模拟作答及手算预期。源码会直接引用这些文件，请保留目录结构。

原型在浏览器内保存本次操作。角色切换仅用于演示，离线文件含全部模拟作答。请勿在此版本中录入真实学生信息。
