# tools/legacy

这里放的是开发过程中用过的一次性补丁/清理脚本，**不参与运行，也不被任何模块 import**。

保留原因：出问题时可回查当时改了什么；不要在新代码里引用它们。

- _clean_db.py —— 清理测试库
- _fix_api_render.py / _fix_syntax.py / _fix_ui.py / _force_fix.py / _patch_ui_chat.py —— 早期的定点修补
