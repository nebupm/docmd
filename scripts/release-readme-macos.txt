docmd: turn documents into Markdown
====================================

docmd runs on your own Mac. Your documents are never sent anywhere.
You drop in PDF, Word, PowerPoint, Excel, HTML or CSV files and get Markdown back.
This bundle is for Macs with Apple silicon (M1 and later).


ONE-TIME SETUP
--------------
Install Docker Desktop (free for personal use and small businesses):
  https://www.docker.com/products/docker-desktop
Open it once and accept its terms.


USING docmd
-----------
1. Unzip this folder (double-click the zip).
2. Double-click "Start docmd.command".
   The first start takes a minute or two. After that it is quick.
3. Your web browser opens docmd at http://localhost:8080
   Drop your documents onto the page, then use Preview and Download.
4. When you are finished, double-click "Stop docmd.command".
   You can also leave it running; it does nothing while it is idle.


IF SOMETHING GOES WRONG
-----------------------
"Start docmd.command can't be opened because it is from an unidentified developer"
   This happens for files that arrived by download or email. Right-click the file,
   choose Open, then click Open in the box that appears. You only need to do this once.

"Docker isn't running"
   Open Docker Desktop. Wait until it says the engine is running, then double-click
   Start docmd.command again. (The launcher also tries to open Docker for you.)

"Another program is using the port"
   Open the file named .env in TextEdit (press Command-Shift-. in Finder to show
   hidden files; if there is no .env, copy .env.example to .env).
   Change the line DOCMD_PORT=8080 to DOCMD_PORT=8081 and save.
   Then run Start docmd.command again, and use http://localhost:8081

The page does not open, or a conversion fails
   Open Terminal, go to this folder, and run:  docker compose logs
   Send that text to whoever set docmd up for you.
