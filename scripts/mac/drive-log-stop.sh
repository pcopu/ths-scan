#!/bin/bash
# Stop the recording (the log is flushed line by line, nothing is lost).
THS_HOME=${THS_HOME:-~/camry}
pkill -f "scan log" && echo stopped || echo "not running"
ls -lt "$THS_HOME"/garage/_incoming/*.log 2>/dev/null | head -3
