$env:PYTHONUTF8 = "1"
$root = "C:\Users\Leo\Desktop\Claude_experiments"
$brain = "$root\second_brain"
$scripts = "C:\Users\Leo\.claude\scripts"
$log = "$brain\daily_update.log"

# 0. Pre-flight health check (alerts if previous run failed silently)
python "$brain\health.py" check 2>&1 | Out-File $log -Append -Encoding utf8

"[$(Get-Date -Format 'yyyy-MM-dd HH:mm')] Starting daily update" | Out-File $log -Append -Encoding utf8

# 1. Sync YouGile
"  yougile_sync --all..." | Out-File $log -Append -Encoding utf8
python "$scripts\yougile_sync.py" --all 2>&1 | Out-File $log -Append -Encoding utf8

# 2. Compile changed sources (cached — only processes new/changed files)
"  compile --all..." | Out-File $log -Append -Encoding utf8
python "$brain\compile.py" --all 2>&1 | Out-File $log -Append -Encoding utf8

# 3. Rebuild briefing with AI signals
"  briefing..." | Out-File $log -Append -Encoding utf8
python "$brain\briefing.py" 2>&1 | Out-File $log -Append -Encoding utf8

# 3a. Cybernetic — diff yesterday's snapshot, then aggregate weights
"  action_diff (yesterday)..." | Out-File $log -Append -Encoding utf8
python "$brain\action_diff.py" 2>&1 | Out-File $log -Append -Encoding utf8

"  briefing_weights..." | Out-File $log -Append -Encoding utf8
python "$brain\briefing_weights.py" 2>&1 | Out-File $log -Append -Encoding utf8

# 3b. Rebuild project graph + public context
"  project_graph..." | Out-File $log -Append -Encoding utf8
python "$brain\project_graph.py" 2>&1 | Out-File $log -Append -Encoding utf8

"  arystan-context..." | Out-File $log -Append -Encoding utf8
python "$root\arystan-context\generate.py" 2>&1 | Out-File $log -Append -Encoding utf8

# 3c. Rebuild memory index
"  memory_index rebuild..." | Out-File $log -Append -Encoding utf8
python "$brain\memory_index.py" rebuild 2>&1 | Out-File $log -Append -Encoding utf8

"[$(Get-Date -Format 'yyyy-MM-dd HH:mm')] Done" | Out-File $log -Append -Encoding utf8

# 4. Post-run health check (records HEALTHY, sends recovery alert if was DEGRADED)
python "$brain\health.py" check 2>&1 | Out-File $log -Append -Encoding utf8
