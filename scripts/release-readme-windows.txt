docmd: turn documents into Markdown
====================================

docmd runs on your own computer. Your documents are never sent anywhere.
You drop in PDF, Word, PowerPoint, Excel, HTML or CSV files and get Markdown back.


ONE-TIME SETUP
--------------
Install Docker Desktop (free for personal use and small businesses):
  https://www.docker.com/products/docker-desktop
Open it once and accept its terms. If it asks you to restart, restart.


USING docmd
-----------
1. Unzip this whole folder first (right-click the zip, choose Extract All).
   Do not run anything from inside the zip file.
2. Double-click "Start docmd".
   The first start takes a minute or two. After that it is quick.
3. Your web browser opens docmd at http://localhost:8080
   Drop your documents onto the page, then use Preview and Download.
4. When you are finished, double-click "Stop docmd".
   You can also leave it running; it does nothing while it is idle.


IF SOMETHING GOES WRONG
-----------------------
"Windows protected your PC" when you double-click Start docmd
   Click "More info", then "Run anyway". Windows shows this for files
   that were downloaded from the internet.

"Docker is not running"
   Open Docker Desktop from the Start menu. Wait until it says the engine is
   running, then double-click Start docmd again.

"Another program is using the port"
   Open the file named .env in Notepad (if you cannot see it, create it by copying
   .env.example). Change the line DOCMD_PORT=8080 to DOCMD_PORT=8081 and save.
   Then double-click Start docmd again, and use http://localhost:8081

The page does not open, or a conversion fails
   Open a Command Prompt in this folder (type cmd in the folder's address bar)
   and run:  docker compose logs
   Send that text to whoever set docmd up for you.

Windows asks whether to allow a network connection (Windows Defender Firewall)
   This only happens if docmd was set up to be shared with other computers.
   Choose "Private networks" only.

Big documents are slow or fail
   Docker Desktop on Windows is limited to part of your computer's memory.
   Ask for help raising it, or try a smaller file.
