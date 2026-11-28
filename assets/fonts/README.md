# assets/fonts

空目录，仅用于启动时把 `QT_QPA_FONTDIR` 指向这里，规避 PySide6 不自带字体目录导致的启动警告：

```
QFontDatabase: Cannot find font directory .../PySide6/lib/fonts
```

中文显示不依赖这里：`ui_main._load_cjk_fonts()` 会显式注册系统字体
（`C:\Windows\Fonts\msyh.ttc` 等），离屏截图同样生效。
