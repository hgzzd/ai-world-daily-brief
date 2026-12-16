#!/bin/zsh
# 两版 × 3 个桌面宽度 × 深浅两种，用无头 Chrome 截首屏。运行：zsh site/proto/shots.sh（需要本机服务在 8765 端口）
cd "$(dirname "$0")"
CH="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
for v in a b; do for t in light dark; do for wh in 1280x800 1600x1000 2327x1083; do
  w=${wh%x*}; h=${wh#*x}
  "$CH" --headless=new --disable-gpu --hide-scrollbars --window-size=$w,$h --virtual-time-budget=4000 \
    --screenshot="shots/$v-$t-$w.png" "http://127.0.0.1:8765/proto/view.html?v=$v&theme=$t" >/dev/null 2>&1
done; done; done
ls shots | wc -l
