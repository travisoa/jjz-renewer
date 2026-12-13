#!/usr/bin/env bash
# 进京证续办 Linux 服务器一键部署，用法见 usage。
# 全部步骤都在 main 里，最后一行才调用：经管道运行（curl … | bash）时，bash 先读完整个脚本，
# 之后才把标准输入换成终端。
set -euo pipefail

repo=${JJZ_REPO:-https://github.com/travisoa/jjz-renewer.git}
script=${BASH_SOURCE[0]:-}

usage() {
  cat <<'EOF'
进京证续办 Linux 服务器一键部署。
用法：bash <(curl -fsSL https://raw.githubusercontent.com/travisoa/jjz-renewer/main/scripts/deploy-linux.sh)
      或在项目目录运行 scripts/deploy-linux.sh；JJZ_DIR 指定安装目录，默认 ~/jjz-renewer。
依次检查环境、安装必选依赖、下载或更新项目、选装可选依赖，再按提示登录、选择车辆、填写地点和办理方式，
最后启用定时任务并询问开机自启。重复运行会更新项目、保留已填的配置，并按新设置替换定时任务。
EOF
}

fail() { echo "部署未完成：$*" >&2; exit 1; }
step() { printf '\n== %s ==\n' "$*"; }
ask_yes() { local answer; read -r -p "$1（y/n）[$2]: " answer; [[ ${answer:-$2} == [yY]* ]]; }
# 从程序输出的那行 JSON 里取 reason，取不到时用给定的说明。
reason() {
  "$py" -c 'import json, sys; print(json.loads(sys.argv[1]).get("reason") or sys.argv[2])' "$1" "$2" 2>/dev/null \
    || echo "$2"
}

install_packages() {
  [[ -n $pm ]] && [[ $(id -u) -eq 0 || -n $sudo ]] || return 1
  if [[ $pm == apt ]]; then
    $sudo apt-get update -qq && $sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "$@"
  else
    $sudo "$pm" install -y -q "$@"
  fi
}
find_python() {
  local name
  for name in python3 python3.13 python3.12 python3.11; do
    if command -v "$name" >/dev/null && "$name" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
      command -v "$name"
      return 0
    fi
  done
  return 1
}
has_ocr() { [[ $(.venv/bin/python -c 'import sys, ddddocr; print("%d.%d" % sys.version_info[:2])' 2>/dev/null) == "$version" ]]; }
installed() { if "$@" >/dev/null 2>&1; then echo "（已安装）"; fi; }
install_ocr() {
  # .venv 须与运行程序的 Python 是同一个小版本；Debian/Ubuntu 的 venv 另有安装包，缺少时才安装。
  if [[ $pm == apt ]] && ! "$py" -c 'import ensurepip' 2>/dev/null; then
    install_packages "python$version-venv" || return 1
  fi
  if ! has_ocr; then "$py" -m venv --clear .venv || return 1; fi
  .venv/bin/python -m pip install --quiet -r requirements.txt
}
install_feishu() {
  if ! command -v npm >/dev/null; then install_packages nodejs npm || return 1; fi
  $sudo npm install -g --silent @larksuite/cli@1.0.98 || return 1
  if ask_yes "现在绑定飞书机器人（按提示在浏览器里完成）" y; then lark-cli config init || true; fi
}

main() {
  case "${1:-}" in -h|--help) usage; exit 0 ;; esac
  # 标准输入不是终端时改从终端读取，才能交互输入。
  if [[ ! -t 0 ]]; then
    (: </dev/tty) 2>/dev/null || { echo "请在交互式终端运行本脚本" >&2; exit 1; }
    exec </dev/tty
  fi

  if command -v apt-get >/dev/null; then pm=apt
  elif command -v dnf >/dev/null; then pm=dnf
  elif command -v yum >/dev/null; then pm=yum
  else pm=""; fi
  sudo=""
  if [[ $(id -u) -ne 0 ]] && command -v sudo >/dev/null; then sudo=sudo; fi

  step "1/6 检查环境"
  [[ $(uname -s) == Linux ]] || fail "本脚本只用于 Linux；macOS 见 README「自动续办」"
  systemctl --user show-environment >/dev/null 2>&1 \
    || fail "当前会话无法使用 systemd 用户实例，请以运行任务的用户直接 SSH 登录后再运行"
  missing=()
  command -v git >/dev/null || missing+=(git)
  command -v openssl >/dev/null || missing+=(openssl)
  [[ -e /usr/share/zoneinfo/Asia/Shanghai ]] || missing+=(tzdata)
  [[ -e /etc/ssl/certs/ca-certificates.crt || -e /etc/pki/tls/certs/ca-bundle.crt ]] || missing+=(ca-certificates)
  py=$(find_python || true)
  [[ -n $py ]] || missing+=(python3.11)
  if ((${#missing[@]})); then echo "缺少必选依赖：${missing[*]}"; else echo "必选依赖都已安装"; fi

  step "2/6 安装必选依赖"
  if ((${#missing[@]})); then
    install_packages "${missing[@]}" \
      || fail "无法自动安装（需要 root 或 sudo，且系统使用 apt、dnf 或 yum），请手动安装：${missing[*]}"
    py=$(find_python || true)
    [[ -n $py ]] || fail "未能安装 Python 3.11 及以上版本，请手动安装后重新运行"
  fi
  echo "使用 $py"

  step "3/6 下载或更新项目"
  # 只有作为项目里的文件运行时才用所在的项目；经 curl 运行时没有脚本文件。
  here=""
  if [[ -f $script ]]; then here=$(cd "$(dirname "$script")/.." && pwd); fi
  if [[ -n $here && -f $here/jjz/cli.py ]]; then project=$here; else project=${JJZ_DIR:-$HOME/jjz-renewer}; fi
  if [[ -d $project/.git ]]; then
    git -C "$project" pull --ff-only -q || echo "未能自动更新（可能有本地修改），继续使用当前版本" >&2
  elif [[ -e $project ]]; then
    [[ -f $project/jjz/cli.py ]] || fail "$project 已存在但不是本项目，请用 JJZ_DIR 指定其他目录"
  else
    git clone -q "$repo" "$project"
  fi
  cd "$project"
  echo "项目目录：$project"

  step "4/6 选装可选依赖"
  version=$("$py" -c 'import sys; print("%d.%d" % sys.version_info[:2])')
  echo "  1. 图形验证码自动识别（推荐：服务器没有图形界面，不装就看不到验证码）$(installed has_ocr)"
  echo "  2. 飞书通知：Node.js 和飞书 CLI lark-cli$(installed command -v lark-cli)"
  echo "  3. tesseract 备用验证码识别$(installed command -v tesseract)"
  default=1
  if has_ocr; then default=0; fi
  read -r -p "选择要安装的编号，多个用空格分隔，0 跳过 [$default]: " picks
  for pick in ${picks:-$default}; do
    case $pick in
      0) ;;
      1) install_ocr || echo "验证码识别安装失败，登录时需要自行识别验证码" >&2 ;;
      2) install_feishu || echo "飞书 CLI 安装失败，可稍后按 docs/notification.md「本机准备」手动安装" >&2 ;;
      3) install_packages "$([[ $pm == apt ]] && echo tesseract-ocr || echo tesseract)" || echo "tesseract 安装失败" >&2 ;;
      *) echo "忽略无效编号：$pick" >&2 ;;
    esac
  done

  step "5/6 登录并配置车辆"
  result=$("$py" -m jjz init) || fail "$(reason "$result" 配置文件准备失败)"
  result=$("$py" -m jjz setup) || fail "$(reason "$result" 配置向导未完成)"

  step "6/6 后台运行与开机自启"
  "$py" -c '
import json, sys
for vehicle in json.loads(sys.argv[1])["vehicles"]:
    ready = "yes" if vehicle["preview"] in ("wait", "preview") else "no"
    print(vehicle["label"], vehicle["service"], vehicle["path"], ready, sep="\t")
' "$result" | while IFS=$'\t' read -r unit service timer ready; do
    # disable 同时撤销 link，再按新生成的单元重新启用。预演未通过的车只停用，排查后由本人加载。
    systemctl --user disable --now "$unit.timer" "$unit.service" >/dev/null 2>&1 || true
    [[ $ready == yes ]] || continue
    systemctl --user --quiet link "$service"
    systemctl --user --quiet enable --now "$timer"
  done
  "$py" -c '
import json, sys
days = "一二三四五六日"
stopped = False
for vehicle in json.loads(sys.argv[1])["vehicles"]:
    times = "、".join(("每周" + days[run["weekday"] - 1] if run["weekday"] else "每天") + " " + run["time"]
                     for run in vehicle["runs"])
    if vehicle["preview"] in ("wait", "preview"):
        mode = "到期自动提交" if vehicle["submission"] else "只校验不提交"
    else:
        stopped = True
        mode = "预演未通过，未启用：" + (vehicle["reason"] or vehicle["preview"])
    print("  " + vehicle["vehicle"] + "：" + times + "，" + mode)
if stopped:
    print("  排查原因后，按 docs/deployment.md「Linux」一节加载未启用的任务。")
' "$result"
  user=${USER:-$(id -un)}
  if [[ $(loginctl show-user "$user" -p Linger --value 2>/dev/null || true) == yes ]]; then
    echo "开机自启已开启"
  elif ask_yes "开机自启：服务器重启后不用登录也照常运行" y; then
    loginctl enable-linger "$user" 2>/dev/null || $sudo loginctl enable-linger "$user" \
      || echo "未能开启开机自启，可运行 sudo loginctl enable-linger $user" >&2
  else
    echo "未开启开机自启：服务器重启后，要登录一次定时任务才会运行"
  fi

  echo
  echo "部署完成。"
  systemctl --user list-timers 'jjz-renew*' --no-pager || true
  echo "查看结果：journalctl --user -u jjz-renew-config.service -n 5 -o cat（其他车辆换成对应的单元名）"
  echo "修改设置：重新运行本脚本"
}

# exit 与调用写在同一行：main 把标准输入换成终端后，bash 不再从那里读下一条命令。
main "$@"; exit
