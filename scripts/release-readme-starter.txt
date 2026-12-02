docmd: turn documents into Markdown
====================================

docmd runs on your own computer. Your documents are never sent anywhere.
You drop in PDF, Word, PowerPoint, Excel, HTML or CSV files and get Markdown back.
This download works on Windows 10/11 and on Macs (Apple silicon or Intel).


ONE-TIME SETUP
--------------
1. Install Docker Desktop (free for personal use and small businesses):
     https://www.docker.com/products/docker-desktop
   Open it once and accept its terms. If it asks you to restart, restart.
2. Make sure the computer is online the first time you start docmd: it downloads
   itself then (a few hundred MB). After that it starts without a download.


USING docmd
-----------
1. Unzip this whole folder first.
   Windows: right-click the zip, choose Extract All. Do not run anything from inside the zip.
   Mac: double-click the zip.
2. Windows: double-click "Start docmd".
   Mac: double-click "Start docmd.command".
   The first start takes a few minutes while docmd downloads. After that it is quick.
3. Your web browser opens docmd at http://localhost:8080
   Drop your documents onto the page, then use Preview and Download.
4. When you are finished, double-click "Stop docmd" (Mac: "Stop docmd.command").
   You can also leave it running; it does nothing while it is idle.


IF SOMETHING GOES WRONG
-----------------------
Windows: "Windows protected your PC"
   Click "More info", then "Run anyway". Windows shows this for files that arrived by
   download. You only need to do it once.

Mac: "Start docmd.command can't be opened because it is from an unidentified developer"
   Right-click the file, choose Open, then click Open in the box that appears.
   You only need to do this once.

"Docker isn't running"
   Open Docker Desktop and wait until it says the engine is running, then start docmd again.

"docmd could not be downloaded"
   The computer is offline, or a firewall blocks Docker. Connect and try again.

"Another program is using the port"
   Open the file named .env in Notepad (Mac: TextEdit; press Command-Shift-. in Finder to
   show hidden files). Change DOCMD_PORT=8080 to DOCMD_PORT=8081 and save.
   Then start docmd again and use http://localhost:8081

The page does not open, or a conversion fails
   Open a terminal (Windows: Command Prompt) in this folder and run:  docker compose logs
   Send that text to whoever set docmd up for you.


GETTING A NEWER VERSION
-----------------------
This download stays on the version it came with. To update, download the newest starter
zip from the Releases page of the project and use it in place of this folder.
