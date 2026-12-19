# DAT-AI on demand (macOS)

Run `./install-on-demand.sh` after installing the existing VieNeu and WhisperX runtimes. This stops the old shared servers and installs a per-user LaunchAgent. The small loopback proxy listens on 18766 and 18767; model workers use 28766 and 28767. A POST starts the corresponding worker. After 300 seconds without requests the worker is stopped. Health checks do not load models. The health response's `state` is `cold` or `warm`, and `ready` indicates the launch script is installed. The first request may take longer while the model loads.

To disable the proxy, run `launchctl bootout gui/$(id -u)/local.dat-ai.on-demand`. Remove the plist in `~/Library/LaunchAgents` to prevent it starting at login. Existing model files are untouched. The old `dat-ai-start.sh` and `dat-ai-stop.sh` manage the legacy resident servers and should not be used while the proxy is enabled. Logs are in `~/Library/Logs/DAT-AI/on-demand.log`.

## LiveSub sessions

LiveSub holds a WhisperX session lease while audio recognition is running. It renews the lease every 20 seconds, including during video pauses. Stopping the session releases the lease. If the app crashes or the release is lost, the lease expires after 60 seconds. Other active leases and requests keep the worker alive. VieNeu retains the five-minute idle policy. LiveDub uses VieNeu for speech synthesis and does not directly use WhisperX.
