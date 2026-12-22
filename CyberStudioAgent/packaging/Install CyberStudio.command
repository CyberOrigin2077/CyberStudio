#!/bin/sh
# Double-click on a Mac: installs CyberStudio, then lists the AI apps it can be added to.
cd -- "$(dirname -- "$0")" || exit 1
if sh ./install.sh; then
    echo
    "${CYBERSTUDIO_PREFIX:-$HOME/.cyberstudio}/venv/bin/cyberstudio" connect || true
else
    echo
    echo "The install did not finish. The message above says why."
fi
printf '\nPress Return to close this window. '
read -r _ || true
