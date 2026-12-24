#!/bin/bash
#
# Installs or updates i-Releaser in this directory (docs/installation.md#install)
#
#   ./setup3.13.sh [--admin USER]
#
#   --admin USER   IBM i user of the first administrator, without a question (docs/features/first-admin-in-setup.md)

set -o errexit

usage() {
  echo "Usage: ./setup3.13.sh [--admin USER]"
}

ADMIN=""
while [ $# -gt 0 ]; do
  case "$1" in
    --admin)
      if [ $# -lt 2 ] || [ -z "$2" ]; then usage >&2; exit 2; fi
      ADMIN="$2"
      shift 2
      ;;
    --admin=?*)
      ADMIN="${1#--admin=}"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      usage >&2
      exit 2
      ;;
  esac
done

# QSH doesn't pass its PATH to PASE programs like this shell
if ! command -v python3.13 > /dev/null && [ -d /QOpenSys/pkgs/bin ]; then
  export PATH="/QOpenSys/pkgs/bin:$PATH"
fi

# Copies the files of a template directory, without overwriting existing files.
# Not the notifications: the template has active rules (docs/bugfixes/sample-notifications-are-sent.md)
copy_templates() {
  mkdir -p "$2"
  for file in "$1"/*; do
    if [ "$file" = etc/examples/notifications.json ]; then
      continue
    fi
    if [ -f "$file" ] && [ ! -e "$2/$(basename "$file")" ]; then
      cp "$file" "$2/"
    fi
  done
}

if [ -d "./.venv" ]; then
  echo "Virtual environment does already exist"
else
  echo "Create virtual environment"
  python3.13 -m venv --system-site-packages ./.venv
fi

echo "Activate virtual environment"
if [ $OSTYPE == 'msys' ] || [ $OSTYPE == 'win32' ] || [ $OSTYPE == 'mingw' ] || [ $OSTYPE == 'mingw32' ]; then
  source .venv/Scripts/activate
else
  source .venv/bin/activate
fi

echo "Update pip"
pip install --upgrade pip

echo "Install all requirements"
pip install -r requirements.txt

copy_templates webapp/etc/examples webapp/etc
copy_templates etc/examples etc
copy_templates scripts/examples scripts

# Only in a new installation, and only the example which runs without changes. The others are templates:
# Administration -> Setup creates workflows from them (docs/features/setup-page.md)
NEW_INSTALLATION=0
if [ ! -d etc/workflows ]; then
  NEW_INSTALLATION=1
  mkdir -p etc/workflows
  cp etc/examples/workflows/parallel_example.json etc/workflows/
fi

# Does nothing if there is already an administrator. The question is in Python: it's the same in every shell
python -m modules.first_admin --setup "$ADMIN"

if [ $NEW_INSTALLATION -eq 1 ]; then
  ADDRESS=$(sed -n "s/^bind *= *[\"']\([^\"']*\)[\"'].*/\1/p" webapp/etc/gunicorn.conf.py)
  PORT="${ADDRESS##*:}"
  echo ""
  echo "i-Releaser is installed. Next steps:"
  echo ""
  echo "  1. Start the web app:            webapp/service start"
  echo "  2. SSH tunnel from your PC:      ssh -L $PORT:$ADDRESS <user>@<your IBM i>"
  echo "  3. Open in your browser:         http://localhost:$PORT"
  echo "  4. Log in as the administrator and open Administration -> Setup"
  echo ""
  echo "Documentation: docs/installation.md"
else
  echo ""
  echo "i-Releaser is updated. Restart the web app first, then the processing service: webapp/service restart"
fi
