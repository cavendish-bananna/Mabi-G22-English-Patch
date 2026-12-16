MABINOGI G22 - ENGLISH LOCALIZATION PATCH
==========================================

What this is
------------
A patch that turns your ORIGINAL (Chinese) Mabinogi G22 client and server files into an English-localized
copy, plus a one-click starter that brings up every server instance in the right order and then launches
the client.

The package contains no game files. It holds only differences (deltas), new English text/art, small exact
text edits and a bundled Python runtime for the launcher hooks. It only works on top of your own original
client and server files. Your originals are never modified: the patcher copies them to a new folder and
patches the copy.

What you need
-------------
* Windows 10/11, 64-bit.
* The original, unmodified G22 client folder (contains Client.exe) and server folder (contains
  GameServer64_ch1). The patcher refuses to run on files it does not recognise.
* SQL Server with the G22 databases restored and the server configuration pointing at it. This package does not
  install SQL Server. The installer asks for your SQL "sa" password at the end and writes it into
  server\DB_XMLServer\Config.xml and server\Authenticator\Config.xml of the NEW copy (press Enter to skip and edit them yourself).
* Antivirus: the original server file GameServer(x64).exe is flagged by Windows Security in some copies of the
  leak. If it is blocked/quarantined, add an exclusion for your original server folder and the new output folder
  (your decision; the patcher never changes antivirus settings), restore the file and run the patcher again.
* About 25 GB of free disk space for the localized copy, plus about 1.3 GB for this package.

Install
-------
Download `MabiG22-English-Localization-Patch.zip` from the [Releases](../../releases) page. This repository holds only
the installer source and these instructions; the patch data is in that download.

1. Extract this package into the folder that holds your original client folder and server folder
   (either loose beside them or in its own subfolder; not inside them).
2. Double-click Install-Localization.cmd.
3. It finds the client and server folders and offers to create MabiG22-Localized beside them. Press Enter to accept.
   If it cannot find them, it asks you to pick them. The new copy's path must use plain English characters
   and be reasonably short.
   (Command line: `Install-Localization.cmd -ClientDir <dir> -ServerDir <dir> -OutDir <new empty dir>`)
4. Wait. Copying and patching can take from 30 minutes to several hours, depending on the disk. The first start
   also spends a few minutes preparing the English server scripts.

It creates <your location>\MabiG22-Localized with Mabinogi\, server\, tools\ and python\, and puts a
"Mabinogi G22 (Localized)" shortcut on your desktop.

Play
----
Use the desktop shortcut (or Start-Mabinogi-Localized.cmd in the new folder).
* If the servers are not running it starts SQL Server (if stopped), then XMLDB, Authenticator, Login, Auction,
  Coordinator, Game server and the NPC worker, one after another, waiting until each one is ready, and then
  launches the client.
* If the servers are already up it only launches the client.
* Start-Mabinogi-Localized.cmd -NoClient  starts or checks the servers only.
* Start-Mabinogi-Localized.cmd -Status    shows which instances are running.
Log file: logs\start-localized.log. The client launcher keeps running in the background while you play.

What is localized
-----------------
* Client: data.pack text catalogs (renamed to the English profile), UI layouts, Smart Content, tooltips and
  guide art; gfxb.pack artwork (minimaps, world map, banners, tutorial guide images, login art); training
  movies; client-side runtime hooks (English fonts and layout fixes, USA-profile compatibility).
* Server: all data\local text tables and db XML tables of every server component, NPC scripts and compiled script
  caches (dialogue, shops, quests), the NPC worker packs, in-game book/web pages and the server name
  (TEST_WORLD).
* Fixes and interface changes: minimap zoom (up to 5x) and a larger, lighter quest marker; quest markers
  over NPC heads and on the minimap without the periodic freeze; moongate, Poulnabrone and Dunbarton map
  fixes; durability shown as a normal number; web links blocked; "Nao" town receptionists removed; crash fixes
  for tutorial and NPC dialogue windows.

What is deliberately NOT included
---------------------------------
Nothing that changes drops, rates or economy is shipped. Your files keep their original values for:
* drop tables (ItemDropType) and item availability additions,
* drop-rate, EXP, skill-training and commerce rate events (the original CompensationTable, LocalData and
  NPCClient event settings stay as the leak shipped them),
* shop stock additions, free Pon appearance/rebirth prices, free bag kits and style tab grants,
* elf equipment race-restriction changes, premium character-card flags and the shortened rebirth wait.
The localization never edits these. If you want different rates, edit the original server files.

Notes
-----
* Server configuration edits that the localized server needs are applied as exact text edits and are skipped
  harmlessly if your file already differs: server name TEST_WORLD (ServerInfo.ini, NPC files), Coordinator
  address 127.0.0.1, LOCALE = CIChina on the login server.
* No accounts or characters are included (no test accounts, no GM entries, no credentials). Create your own account
  in your database.
* Per-account/character data lives in your SQL databases and is never touched.
* Run the localized client only through the shortcut: the launcher injects the English-profile hooks.
* The English text includes machine translation that has not been fully proofread.
* Only use this on files you are entitled to use. The package does not include or redistribute the game
  data itself; it includes text and art that were derived from or adapted for it.
