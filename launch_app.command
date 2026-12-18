#!/usr/bin/env bash
cd "$(dirname "$0")" || exit 1
./launch_app.sh "$@"
status=$?
if [[ $status -ne 0 ]]; then
  echo ""
  read -r -p "Tekan Enter untuk menutup jendela..." _
fi
exit $status
