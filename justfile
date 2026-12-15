# Контейнер devenv для проекта, из которого запущен just: https://github.com/gelerum/devenv
# compose-файлы - из этой папки, со всеми локальными правками. Из main на GitHub - remote.just
# Ставится один раз (именно import, симлинк не подойдёт):
#   echo "import '$PWD/justfile'" > ~/.justfile

set quiet
# Без ">>>> Executing external compose provider" от podman
export PODMAN_COMPOSE_WARNING_LOGS := "false"

repo := source_directory()
# Откуда брать compose-файлы; remote.just подменяет на GitHub
src := repo + "/"
# Проект — указанный каталог, корень git-репозитория или текущая папка.
root := shell('if [ -n "${DEVENV_PROJECT_ROOT:-}" ]; then cd -- "$1" && cd -- "$DEVENV_PROJECT_ROOT" && pwd -P; else git -C "$1" rev-parse --show-toplevel 2>/dev/null || printf "%s\n" "$1"; fi', invocation_directory())
# Изолируем контейнер и том Prime даже у одноимённых checkout'ов.
project_label := replace_regex(replace_regex(lowercase(file_name(root)), '[^a-z0-9_-]', ''), '^[_-]+', '')
project_hash := shell('hash=$(printf "%s" "$1" | sha256sum) && printf "%.16s" "$hash"', root)
project := "devenv-" + project_label + "-" + project_hash
container := project + "-dev-1"
local := if path_exists(root / "compose.local.yaml") == "true" { "-f compose.local.yaml" } else { "" }
gpu := if path_exists("/dev/nvidiactl") == "true" { "-f '" + src + "compose.gpu.yaml'" } else { "" }
# Без --progress quiet: прогресс скачивания образа
compose_loud := "cd '" + root + "' && podman compose -p " + project + " -f '" + src + "compose.base.yaml' " + local + " " + gpu
compose := replace(compose_loud, "podman compose", "podman compose --progress quiet")
worktrees := root + ".agent"
dotfiles := env("DEVENV_DOTFILES", parent_directory(repo) / "dotfiles")
agent := "podman compose --progress quiet -f '" + src + "compose.task.yaml' " + local + " " + gpu
# Общие тома external: создаём сами, чтобы compose не приписывал их первому проекту.
# Рабочие конфиги уже должны быть мигрированы или получены через Syncthing.
volumes := "python3 '" + repo + "/scripts/agent_storage.py' init && for v in devenv-cache devenv-mason; do podman volume exists $v || podman volume create $v >/dev/null; done"

# compose только для создания: каждый его вызов ~1с
# Зайти в контейнер; не удалять его, пока работают Jupyter или daemon Prime.
# [default]: без него just через import не считает рецепт рецептом по умолчанию
[default]
default:
    [ "$(podman inspect -f '{{{{.State.Running}}' {{container}} 2>/dev/null)" = true ] || { {{volumes}} && {{compose}} up -d -y; }
    -podman exec -it {{container}} zsh
    [ "$(podman inspect -f '{{{{len .ExecIDs}}' {{container}})" != 0 ] || podman exec {{container}} devenv-jupyter --status >/dev/null 2>&1 || podman exec {{container}} prime-agent status --json 2>/dev/null | grep -Eq '"status":[[:space:]]*"(current|stale)"' || podman rm -f {{container}} >/dev/null

up:
    {{volumes}}
    {{compose}} up -d -y

# IDE из образа, kernel из .venv проекта. Процесс не привязан к SSH/exec-шеллу.
jupyter:
    {{volumes}}
    {{compose}} up -d -y
    podman exec {{container}} devenv-jupyter --detach

# Не открывать Prime или его том у одноимённого проекта в другом каталоге.
[private]
_prime-container:
    workspace=$(podman inspect --type container -f '{{{{.Config.WorkingDir}}' {{container}} 2>/dev/null) || workspace='{{root}}'; [ "$workspace" = '{{root}}' ] || { printf 'Container %s belongs to %s, not %s\n' '{{container}}' "$workspace" '{{root}}' >&2; exit 1; }
    [ "$(podman inspect -f '{{{{.State.Running}}' {{container}} 2>/dev/null)" = true ] || { {{volumes}} && {{compose}} up -d -y; }
    workspace=$(podman inspect --type container -f '{{{{.Config.WorkingDir}}' {{container}}) && [ "$workspace" = '{{root}}' ] || { printf 'Cannot verify the workspace of %s\n' '{{container}}' >&2; exit 1; }

# Оставляем проектный контейнер живым после выхода из клиента Prime.
[positional-arguments]
prime *args: _prime-container
    podman exec -it {{container}} prime-agent "$@"

# Явно включить профиль в локальном томе текущего проекта.
prime-setup: _prime-container
    podman exec {{container}} /usr/bin/python3 /usr/local/lib/devenv/prime_setup.py

# Готовый граф без агента: отдельный одноразовый контейнер, Ctrl+C останавливает.
# Явный publish работает и без ports в compose.local.yaml; наружу порт не открыт.
[positional-arguments]
understand port="5173":
    {{volumes}}
    {{compose}} run --rm --no-deps -p "127.0.0.1:$1:$1" --entrypoint devenv-understand dev '{{root}}' --host 0.0.0.0 --port "$1"

# OAuth on demand: no callback ports on the long-lived project/task containers.
[positional-arguments]
slides-login port="8768":
    #!/usr/bin/env bash
    set -euo pipefail
    port=$1
    if [[ ! $port =~ ^[1-9][0-9]{3,4}$ ]] || (( port < 1024 || port > 65535 )); then
      echo 'Expected a callback port between 1024 and 65535.' >&2
      exit 1
    fi
    auth="$HOME/.config/devenv/agents/pi/auth/google-slides"
    if [[ ! -r "$auth/client.json" ]]; then
      printf 'Save the downloaded Google OAuth Desktop app JSON as %s/client.json first.\n' "$auth" >&2
      exit 1
    fi
    code=/opt/dotfiles/pi/.pi/agent/extensions/google-slides/login.ts
    podman run --rm --init --userns=keep-id --cap-drop=ALL --security-opt=no-new-privileges \
      --publish "127.0.0.1:$port:$port" --volume "$auth:/run/slides-auth:z" \
      --env PI_SLIDES_AUTH_DIR=/run/slides-auth --entrypoint /usr/local/bin/bun \
      "${DEVENV_IMAGE:-ghcr.io/gelerum/devenv:latest}" "$code" "$port"

jupyter-status:
    podman exec {{container}} devenv-jupyter --status

# Содержит секретный login token — не публиковать вывод.
jupyter-url:
    podman exec {{container}} devenv-jupyter --url

# Останавливает также kernels: сначала сохраните ноутбуки/вычисления.
jupyter-stop:
    podman exec {{container}} devenv-jupyter --stop

down:
    {{compose}} down

pull:
    {{compose_loud}} pull

# Собрать образ из Dockerfile (тег тот же, что у образа из CI). dotfiles - из соседней
# папки ../dotfiles или DEVENV_DOTFILES как есть, с незакоммиченными правками; нет папки - с GitHub
build:
    podman build -t "${DEVENV_IMAGE:-ghcr.io/gelerum/devenv:latest}" {{ if path_exists(dotfiles) == "true" { "--build-context dotfiles='" + dotfiles + "' --label devenv.dotfiles.ref=local" } else { "" } }} '{{repo}}'

# Одноразовый Pi с доступом к rootless Docker хоста. Только явный запуск.
[positional-arguments]
pi-host-docker *args:
    #!/usr/bin/env bash
    set -euo pipefail
    cd {{quote(root)}}
    if [[ $(pwd -P) == "$(cd -- "$HOME" && pwd -P)" ]]; then
      echo 'Refusing to mount HOME as the workspace: it masks the container home.' >&2
      echo 'From your project directory, retry with DEVENV_PROJECT_ROOT="$PWD".' >&2
      exit 1
    fi
    socket="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/docker.sock"
    if [[ ! -S "$socket" ]]; then
      printf 'Rootless Docker socket missing: %s\nCheck: systemctl --user status docker\n' "$socket" >&2
      exit 1
    fi
    security=$(env -u DOCKER_CONTEXT DOCKER_HOST="unix://$socket" docker info --format '{{{{range .SecurityOptions}}{{{{println .}}{{{{end}}')
    if ! grep -Fxq 'name=rootless' <<<"$security"; then
      echo 'Docker did not report rootless mode; refusing to launch.' >&2
      exit 1
    fi
    export DEVENV_HOST_DOCKER_SOCKET="$socket"
    printf 'Pi can control your host Docker and access files readable by its daemon.\n' >&2
    {{volumes}}
    podman build -t localhost/devenv-host-docker:local \
      --build-arg "DEVENV_BASE=${DEVENV_IMAGE:-ghcr.io/gelerum/devenv:latest}" \
      -f {{quote(repo / "Dockerfile.host-docker")}} {{quote(repo)}}
    # Keep the Compose provider on Podman, even from a shell configured for Docker.
    env -u DOCKER_HOST -u DOCKER_CONTEXT podman compose -p {{project}}-host-docker \
      -f {{quote(repo / "compose.base.yaml")}} {{local}} -f {{quote(repo / "compose.host-docker.yaml")}} \
      run --rm --no-deps dev pi "$@"

# Явный перенос старых данных; оригиналы не удаляются, конфликты не затираются.
migrate-agents:
    python3 '{{repo}}/scripts/agent_storage.py' migrate --dotfiles '{{dotfiles}}'

# Переход между устройствами: сначала завершить ВСЕ клиенты Codex.
agents-snapshot:
    python3 '{{repo}}/scripts/agent_storage.py' snapshot

agents-restore:
    python3 '{{repo}}/scripts/agent_storage.py' restore

# Агент в worktree <проект>.agent/<task> на ветке <task>
agent task:
    cd '{{root}}' && { [ -d '{{worktrees}}/{{task}}' ] || git worktree add '{{worktrees}}/{{task}}' '{{task}}' 2>/dev/null || git worktree add -b '{{task}}' '{{worktrees}}/{{task}}'; }
    {{volumes}}
    cd '{{root}}' && TASK='{{task}}' {{agent}} -p '{{replace_regex('agent-' + project + '-' + lowercase(task), '[^a-z0-9_-]', '-')}}' up -d -y

agent-shell task:
    podman exec -it '{{replace_regex('agent-' + project + '-' + lowercase(task), '[^a-z0-9_-]', '-')}}-dev-1' zsh

agent-down task:
    cd '{{root}}' && TASK='{{task}}' {{agent}} -p '{{replace_regex('agent-' + project + '-' + lowercase(task), '[^a-z0-9_-]', '-')}}' down
