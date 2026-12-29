# DXS Jarvis installer

`DXS Jarvis.exe`, at the root of the repository, is one window without a console.
`montar.sh` builds it from `instalador.cpp` (C++17, Win32, GDI+) with mingw; the
icon, three DXS fonts and the manifest are inside, and nothing has to be installed
first. It asks for no administrator password.

## What it does

- **Alone** (no `src\desktop_app` beside it): installs into
  `%USERPROFILE%\DXS-Jarvis`. Downloads the repository, prepares Python 3.12 with
  uv, installs `requirements-dxs.lock.txt`, creates the shortcut on the desktop and
  opens Jarvis. With Jarvis already there it offers to open or install again.
- **Beside Jarvis**: opens him at once when the packages match the lock file,
  otherwise installs what is missing. `--atualizar --espera <process>` is how
  `scripts/dxs_launch.pyw` calls it after an update that changed the lock file.

## Rules

- Every program it runs is hidden, in a job that ends with the window. Closing
  while it works takes a second click on the X; the next run goes on from there.
- `.venv`, `tools`, `logs`, `.cache` and `.git` are never replaced by a download,
  and no name in the archive may leave the folder.
- It does not install over a Jarvis that is open: it says so and offers to try again.
- An update that fails opens Jarvis with the packages he had (`--sem-conferir`),
  and the next start tries again.
- The bar follows what the installer of packages writes to disk, slowing down near
  the end, since the total is not known beforehand.
- What it did goes to `logs\instalar.log`, one click away when something fails.

`ABRIR_DXS_JARVIS.bat` calls it, and keeps its own way of installing for a PC that
does not let the program run.
