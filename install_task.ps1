# Inscrit la mise à jour hebdomadaire (lundi 9 h) dans le Planificateur de tâches de l'utilisateur courant.
# Si le PC est éteint ou en veille à 9 h, la tâche part dès qu'il est de nouveau disponible.
$root = $PSScriptRoot
$action = New-ScheduledTaskAction -Execute "$root\.venv\Scripts\python.exe" -Argument "update.py" -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday -At 9:00
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RunOnlyIfNetworkAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 3) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName "LLM Pareto Explorer - relevé hebdo" -Action $action -Trigger $trigger -Settings $settings -Description "Relève les prix et scores des LLM, complète l'historique, publie sur GitHub et Vercel." -Force
