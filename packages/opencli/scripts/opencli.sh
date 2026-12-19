#!/bin/sh
set -e

if [ "$#" -ne 1 ]; then
    echo "Expected only the recipe action" >&2
    exit 2
fi
case "$1" in
    skills)
        # Recipes run in this script directory. Keep skills out of the checkout.
        npx skills add jackwener/opencli --global
        ;;
    check) ;;
    *) echo "Unknown OpenCLI action" >&2; exit 2 ;;
esac

# Report daemon status even when the browser is disconnected.
doctor_status=0
opencli doctor || doctor_status=$?
opencli daemon status
exit "$doctor_status"
