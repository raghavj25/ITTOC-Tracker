# ITT/OC seat notifier

Watches the public ICAI "Launch Batch Details" page
(icaionlineregistration.org/launchbatchdetail.aspx) and sends a push alert when
a batch for your city/course appears, disappears, or any seat number changes
(even by one). Runs free on GitHub Actions, about every 5-10 minutes.

## Setup
1. Install the **ntfy** app and subscribe to a private topic, e.g. `ittoc-x7k2q9`.
2. Create a private GitHub repo and upload everything here (keep `.github`).
3. Repo > Settings > Secrets and variables > Actions > secret `NTFY_TOPIC` = your topic.
4. Actions > check-batches > **Run workflow**. This form is where you choose:
   - Region, City (e.g. Kolkata), Course (ITT = "ICITSS - Information Technology", OC = "ICITSS - Orientation Course").
   - Run it again with another city/course to watch more than one. "Remove earlier preferences" starts over.
5. You get a "Watching ..." alert listing the current batches and seats. After that, only changes alert.

## If it fails
I wrote this without being able to open the page. If you get a "Batch watcher
problem" alert, or no "Watching" alert, run the workflow with **Debug** ticked,
then send me the log output (and the `debug-html` artifact). It prints every
dropdown and table it sees, so the fix is quick.

Local use: `python watcher.py setup` (asks questions), then `python watcher.py check`.
