# DNAUID

<p align="center">
  <a href="https://github.com/tyql688/DNAUID"><img src="ICON.png" width="256" height="256" alt="DNAUID"></a>
<h1 align = "center">DNAUID 1.0</h1>
<h4 align = "center">🚧支持OneBot(QQ)、QQ频道、微信、开黑啦、Telegram的全功能二重螺旋Bot插件🚧</h4>
<div align = "center">
        <a href="https://docs.sayu-bot.com/" target="_blank">安装文档</a> &nbsp; · &nbsp;
        <a href="https://docs.sayu-bot.com/PluginsHelp/DNAUID.html" target="_blank">指令列表</a> &nbsp; · &nbsp;
        <a href="https://docs.sayu-bot.com/常见问题/">常见问题</a>
</div>

## 丨安装提醒

> **注意：该插件为[早柚核心(gsuid_core)](https://github.com/Genshin-bots/gsuid_core)
> 的扩展，具体安装方式可参考[GenshinUID](https://github.com/KimigaiiWuyi/GenshinUID)**
>
> **如果已经是最新版本的`gsuid_core`, 可以直接对 bot 发送`core安装插件DNAUID`，然后重启 core 以应用安装**
>
> 如使用命令缺失素材可尝试使用命令`dna下载全部资源`
>
> 支持 NoneBot2 & HoshinoBot & ZeroBot & YunzaiBot 的二重螺旋 Bot 插件
>
> 🚧 插件目前还在施工中，功能快速迭代中...🚧
>
> 交流反馈群 662548513
>
> ✨ 如果需要添加其他二重螺旋相关功能欢迎在 issues 中提出 ✨

## 丨数据来源

角色/武器面板与本地伤害计算的数据来自 **[DNA Builder（dna-builder）](https://github.com/pa001024/dna-builder)** 的公开数据包（MIT License），在此感谢作者 pa001024。

- 角色面板与 DOB 构筑需要 `dna-builder-sdk>=0.5.1`。插件启动时可自动升级 SDK。
- 插件启动时检查 DOB 数据版本，之后每小时检查一次。最新版整包格式超出 SDK 支持范围时，插件通过 `gameData` 同步角色、武器、魔之楔和升华等数据。
- 同步失败时保留本地数据。首次同步失败且本地没有缓存时，插件会尝试下载最新的兼容整包。
- bot 主人可发送 `dna更新数据包` 检查更新。`dna数据包状态` 和面板图页脚会显示整包版本或 `gameData` 同步时间。
- DOB 卡片的基础对照值取同等级空装备面板
- DOB 计算失败的构筑显示原因，不参与 DPS 排名；角色构筑列表保留选择序号

## 丨其他

- 本项目仅供学习使用，请勿用于商业用途
- [GPL-3.0 License](https://github.com/tyql688/DNAUID/blob/master/LICENSE)

## 致谢

- [Wuyi 无疑](https://github.com/KimigaiiWuyi)
- [DNA Builder（dna-builder）](https://github.com/pa001024/dna-builder) — 面板数据包与计算口径

## 攻略组

- [狩月庭攻略组](https://space.bilibili.com/3546915226519877)
- [猫冬](https://space.bilibili.com/91489061)
