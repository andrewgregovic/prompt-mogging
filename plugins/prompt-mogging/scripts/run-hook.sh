#!/bin/sh

# Leave the host's hook payload on stdin for the selected interpreter.
for interpreter in python python3; do
    if "$interpreter" -c 'import sys; sys.exit(sys.version_info < (3, 9))' </dev/null >/dev/null 2>&1; then
        exec "$interpreter" "${0%/*}/pm_hook.py" "$@"
    fi
done

printf '%s\n' 'Prompt Mogging requires Python 3.9 or later. Make a supported python or python3 available on the hook PATH.' >&2
exit 1
