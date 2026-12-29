// DXS Jarvis installer: one window, no console.
//
// Alone, it downloads Jarvis, prepares Python and its packages, creates the
// shortcut and opens him. Beside an installed Jarvis (`src\desktop_app` next to
// it) it only installs what an update changed. See installer/dxs/instalador.spec.md.
#include <winsock2.h>
#include <windows.h>
#include <windowsx.h>
#include <objidl.h>
#include <shlobj.h>
#include <shellapi.h>
#include <tlhelp32.h>
#include <wininet.h>
#include <algorithm>
#include <cmath>
#include <functional>
#include <mutex>
#include <string>
#include <thread>
#include <vector>
using std::max;
using std::min;
#include <gdiplus.h>
#include "miniz.h"

namespace gp = Gdiplus;
using std::wstring;
using std::string;

// ── what it needs to know ──────────────────────────────────────────────
static const wchar_t *JARVIS_URL = L"https://github.com/Davizzxs11/dxs-jarvis/archive/refs/heads/main.zip";
static const wchar_t *UV_URL = L"https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip";
static const wchar_t *KEEP[] = {L".venv", L"tools", L"logs", L".cache", L".git"};   // never replaced by a download
static const ULONGLONG ROOM_NEEDED = 6ull << 30;
static const int W = 620, H = 520, MARGIN = 30;
static const double PI = 3.14159265358979;

enum class Mode { Start, Installed, Working, Done, Failed };

struct Shared {                         // written by the worker, read by the window
    std::mutex lock;
    Mode mode = Mode::Start;
    int step = 0;
    double progress = 0;
    wstring title, detail;
    HANDLE child = nullptr;             // the process whose writes move the bar
    double from = 0, to = 0, expected = 0;
} shared;

static wstring root;                    // where Jarvis lives
static bool updating = false;           // only the packages, called by Jarvis himself
static DWORD wait_for = 0;              // process that has to end first
static HANDLE job = nullptr;
static bool closing = false;

// ── files ──────────────────────────────────────────────────────────────
static wstring wide(const string &text) {
    int size = MultiByteToWideChar(CP_UTF8, 0, text.data(), (int)text.size(), nullptr, 0);
    wstring out(size, 0);
    MultiByteToWideChar(CP_UTF8, 0, text.data(), (int)text.size(), &out[0], size);
    return out;
}

static string narrow(const wstring &text) {
    int size = WideCharToMultiByte(CP_UTF8, 0, text.data(), (int)text.size(), nullptr, 0, nullptr, nullptr);
    string out(size, 0);
    WideCharToMultiByte(CP_UTF8, 0, text.data(), (int)text.size(), &out[0], size, nullptr, nullptr);
    return out;
}

static bool exists(const wstring &path) { return GetFileAttributesW(path.c_str()) != INVALID_FILE_ATTRIBUTES; }

static bool read_file(const wstring &path, string &out) {
    HANDLE file = CreateFileW(path.c_str(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, nullptr, OPEN_EXISTING, 0, nullptr);
    if (file == INVALID_HANDLE_VALUE) return false;
    out.clear();
    char buffer[65536];
    DWORD got = 0;
    BOOL fine;
    while ((fine = ReadFile(file, buffer, sizeof buffer, &got, nullptr)) && got) out.append(buffer, got);
    CloseHandle(file);
    return fine;
}

static bool write_file(const wstring &path, const void *data, size_t size, bool append = false) {
    SHCreateDirectoryExW(nullptr, path.substr(0, path.find_last_of(L'\\')).c_str(), nullptr);
    HANDLE file = CreateFileW(path.c_str(), append ? FILE_APPEND_DATA : GENERIC_WRITE, FILE_SHARE_READ, nullptr, append ? OPEN_ALWAYS : CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (file == INVALID_HANDLE_VALUE) return false;
    const char *at = (const char *)data;
    bool fine = true;
    while (size && fine) {
        DWORD part = (DWORD)min<size_t>(size, 1 << 20), wrote = 0;
        fine = WriteFile(file, at, part, &wrote, nullptr) && wrote == part;
        at += wrote;
        size -= wrote;
    }
    CloseHandle(file);
    return fine;
}

static wstring log_path() { return root + L"\\logs\\instalar.log"; }

static void note(const wstring &line) {
    SYSTEMTIME now;
    GetLocalTime(&now);
    wchar_t when[32];
    swprintf(when, 32, L"%02d/%02d %02d:%02d:%02d ", now.wDay, now.wMonth, now.wHour, now.wMinute, now.wSecond);
    string text = narrow(when + line) + "\r\n";
    write_file(log_path(), text.data(), text.size(), true);
}

static wstring lock_file() { return root + L"\\requirements-dxs.lock.txt"; }
static wstring stamp_file() { return root + L"\\.venv\\dxs-instalado.txt"; }
static wstring pythonw() { return root + L"\\.venv\\Scripts\\pythonw.exe"; }

static bool packages_ready() {
    string wanted, have;
    return exists(pythonw()) && read_file(lock_file(), wanted) && read_file(stamp_file(), have) && wanted == have;
}

// ── telling the window ─────────────────────────────────────────────────
static void tell(int step, const wstring &title, const wstring &detail, double from, double to) {
    std::lock_guard<std::mutex> hold(shared.lock);
    shared.step = step;
    shared.title = title;
    shared.detail = detail;
    shared.from = from;
    shared.to = to;
    shared.progress = max(shared.progress, from);
}

static void tell_detail(const wstring &detail) {
    std::lock_guard<std::mutex> hold(shared.lock);
    shared.detail = detail;
}

static void tell_part(double part) {
    std::lock_guard<std::mutex> hold(shared.lock);
    shared.progress = max(shared.progress, shared.from + (shared.to - shared.from) * min(1.0, part));
}

struct Problem { wstring text; };

static wstring megabytes(double bytes) {
    wchar_t text[40];
    if (bytes >= 1e9) swprintf(text, 40, L"%.1f GB", bytes / 1e9); else swprintf(text, 40, L"%.0f MB", bytes / 1e6);
    for (wchar_t *c = text; *c; c++) if (*c == L'.') *c = L',';
    return text;
}

// ── steps ──────────────────────────────────────────────────────────────
static string download(const wstring &url, double usual) {
    HINTERNET net = InternetOpenW(L"DXS-Jarvis", INTERNET_OPEN_TYPE_PRECONFIG, nullptr, nullptr, 0);
    HINTERNET page = net ? InternetOpenUrlW(net, url.c_str(), nullptr, 0, INTERNET_FLAG_RELOAD | INTERNET_FLAG_NO_CACHE_WRITE | INTERNET_FLAG_NO_UI, 0) : nullptr;
    DWORD status = 0, size = sizeof status, total = 0;
    if (page) HttpQueryInfoW(page, HTTP_QUERY_STATUS_CODE | HTTP_QUERY_FLAG_NUMBER, &status, &size, nullptr);
    size = sizeof total;
    if (page && !HttpQueryInfoW(page, HTTP_QUERY_CONTENT_LENGTH | HTTP_QUERY_FLAG_NUMBER, &total, &size, nullptr)) total = 0;
    string body;
    bool fine = page && status == 200;
    char buffer[65536];
    DWORD got = 0;
    while (fine && !closing) {
        if (!InternetReadFile(page, buffer, sizeof buffer, &got)) fine = false;
        if (!fine || !got) break;
        body.append(buffer, got);
        tell_part(body.size() / (total ? (double)total : max(usual, body.size() * 1.1)));
        tell_detail(megabytes((double)body.size()) + (total ? L" de " + megabytes(total) : L""));
    }
    DWORD error = GetLastError();
    if (page) InternetCloseHandle(page);
    if (net) InternetCloseHandle(net);
    if (!fine || body.empty() || (total && body.size() != total)) {
        note(L"download: " + url + L" status " + std::to_wstring(status) + L" erro " + std::to_wstring(error));
        throw Problem{L"Não consegui baixar. Vê se a internet tá boa e tenta de novo."};
    }
    return body;
}

// The whole archive into `folder`. `strip`: leave out its top folder, as GitHub archives have one.
static void unpack(const string &archive, const wstring &folder, bool strip) {
    mz_zip_archive zip = {};
    if (!mz_zip_reader_init_mem(&zip, archive.data(), archive.size(), 0)) throw Problem{L"O arquivo baixado veio quebrado. Tenta de novo."};
    mz_uint count = mz_zip_reader_get_num_files(&zip);
    wstring problem;
    for (mz_uint i = 0; i < count && problem.empty() && !closing; i++) {
        mz_zip_archive_file_stat info;
        if (!mz_zip_reader_file_stat(&zip, i, &info) || info.m_is_directory) continue;
        wstring name = wide(info.m_filename);
        if (strip) {
            size_t cut = name.find(L'/');
            if (cut == wstring::npos) continue;
            name = name.substr(cut + 1);
        }
        std::replace(name.begin(), name.end(), L'/', L'\\');
        wstring top = name.substr(0, name.find(L'\\'));
        bool skip = name.empty() || name[0] == L'\\' || name.find(L':') != wstring::npos || (L"\\" + name + L"\\").find(L"\\..\\") != wstring::npos;
        if (strip) for (const wchar_t *kept : KEEP) skip = skip || !lstrcmpiW(top.c_str(), kept);
        if (skip) continue;
        size_t size = 0;
        void *data = mz_zip_reader_extract_to_heap(&zip, i, &size, 0);
        if (!data && info.m_uncomp_size) problem = L"O arquivo baixado veio quebrado. Tenta de novo.";
        else if (!write_file(folder + L"\\" + name, data, size)) {
            note(L"nao gravou " + name + L" erro " + std::to_wstring(GetLastError()));
            problem = L"Não consegui gravar em " + folder + L". Fecha o Jarvis se ele estiver aberto e tenta de novo.";
        }
        mz_free(data);
        tell_part((i + 1.0) / count);
    }
    mz_zip_reader_end(&zip);
    if (!problem.empty()) throw Problem{problem};
}

// Runs hidden. `line` gets each line it writes. `expected`: bytes it usually writes to disk, to move the bar.
static DWORD run(const wstring &command, double expected, const std::function<void(const wstring &)> &line) {
    SECURITY_ATTRIBUTES inherit = {sizeof inherit, nullptr, TRUE};
    HANDLE out = nullptr, in = nullptr;
    CreatePipe(&out, &in, &inherit, 0);
    SetHandleInformation(out, HANDLE_FLAG_INHERIT, 0);
    HANDLE nothing = CreateFileW(L"NUL", GENERIC_READ, FILE_SHARE_READ, &inherit, OPEN_EXISTING, 0, nullptr);
    STARTUPINFOW start = {sizeof start};
    start.dwFlags = STARTF_USESTDHANDLES;
    start.hStdInput = nothing;
    start.hStdOutput = start.hStdError = in;
    PROCESS_INFORMATION made = {};
    std::vector<wchar_t> text(command.begin(), command.end());
    text.push_back(0);
    note(command);
    BOOL started = CreateProcessW(nullptr, text.data(), nullptr, nullptr, TRUE, CREATE_NO_WINDOW | CREATE_SUSPENDED, nullptr, root.c_str(), &start, &made);
    CloseHandle(in);
    CloseHandle(nothing);
    if (!started) {
        note(L"nao abriu, erro " + std::to_wstring(GetLastError()));
        CloseHandle(out);
        return (DWORD)-1;
    }
    AssignProcessToJobObject(job, made.hProcess);
    ResumeThread(made.hThread);
    {
        std::lock_guard<std::mutex> hold(shared.lock);
        shared.child = made.hProcess;
        shared.expected = expected;
    }
    string pending;
    char buffer[4096];
    DWORD got = 0;
    while (ReadFile(out, buffer, sizeof buffer, &got, nullptr) && got) {
        pending.append(buffer, got);
        size_t end;
        while ((end = pending.find('\n')) != string::npos) {
            string one = pending.substr(0, end);
            pending.erase(0, end + 1);
            while (!one.empty() && (one.back() == '\r' || one.back() == ' ')) one.pop_back();
            if (one.empty()) continue;
            note(L"  " + wide(one));
            line(wide(one));
        }
    }
    WaitForSingleObject(made.hProcess, INFINITE);
    DWORD code = 1;
    GetExitCodeProcess(made.hProcess, &code);
    {
        std::lock_guard<std::mutex> hold(shared.lock);
        shared.child = nullptr;
    }
    CloseHandle(out);
    CloseHandle(made.hThread);
    CloseHandle(made.hProcess);
    note(L"fim, codigo " + std::to_wstring(code));
    return code;
}

static bool jarvis_is_open() {
    bool open = false;
    HANDLE all = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    PROCESSENTRY32W one = {sizeof one};
    for (BOOL more = Process32FirstW(all, &one); more && !open; more = Process32NextW(all, &one)) {
        HANDLE process = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, one.th32ProcessID);
        wchar_t path[1024];
        DWORD size = 1024;
        if (process && one.th32ProcessID != GetCurrentProcessId() && QueryFullProcessImageNameW(process, 0, path, &size))
            open = !_wcsnicmp(path, (root + L"\\").c_str(), root.size() + 1);
        if (process) CloseHandle(process);
    }
    CloseHandle(all);
    return open;
}

static void make_shortcut() {
    PWSTR desktop = nullptr;
    if (FAILED(SHGetKnownFolderPath(FOLDERID_Desktop, 0, nullptr, &desktop))) return;
    wstring place = wstring(desktop) + L"\\DXS Jarvis.lnk";
    CoTaskMemFree(desktop);
    IShellLinkW *link = nullptr;
    IPersistFile *file = nullptr;
    HRESULT done = CoCreateInstance(CLSID_ShellLink, nullptr, CLSCTX_INPROC_SERVER, IID_IShellLinkW, (void **)&link);
    if (SUCCEEDED(done)) {
        link->SetPath(pythonw().c_str());
        link->SetArguments((L"\"" + root + L"\\scripts\\dxs_launch.pyw\"").c_str());
        link->SetWorkingDirectory(root.c_str());
        link->SetIconLocation((root + L"\\src\\desktop_app\\desktop_assets\\icon_listening.ico").c_str(), 0);
        link->SetDescription(L"DXS Jarvis");
        done = link->QueryInterface(IID_IPersistFile, (void **)&file);
    }
    if (SUCCEEDED(done)) done = file->Save(place.c_str(), TRUE);
    if (file) file->Release();
    if (link) link->Release();
    note(FAILED(done) ? L"atalho nao criado" : L"atalho criado");
}

static bool open_jarvis(bool as_it_is = false) {
    STARTUPINFOW start = {sizeof start};
    PROCESS_INFORMATION made = {};
    wstring command = L"\"" + pythonw() + L"\" \"" + root + L"\\scripts\\dxs_launch.pyw\"" + (as_it_is ? L" --sem-conferir" : L"");
    std::vector<wchar_t> text(command.begin(), command.end());
    text.push_back(0);
    BOOL fine = CreateProcessW(nullptr, text.data(), nullptr, nullptr, FALSE, 0, nullptr, root.c_str(), &start, &made);
    if (fine) {
        CloseHandle(made.hThread);
        CloseHandle(made.hProcess);
    }
    return fine;
}

static wstring plain_uv(const wstring &line) {
    size_t at = line.find_first_not_of(L' ');
    wstring text = at == wstring::npos ? L"" : line.substr(at);
    if (text.rfind(L"Downloading ", 0) == 0) return L"Baixando " + text.substr(12);
    if (text.rfind(L"Downloaded ", 0) == 0) return L"Baixou " + text.substr(11);
    if (text.rfind(L"Resolved ", 0) == 0) return L"Conferindo a lista";
    if (text.rfind(L"Prepared ", 0) == 0) return L"Colocando tudo no lugar";
    return L"";
}

static void work(bool fetch) {
    CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);
    try {
        if (wait_for) {
            HANDLE before = OpenProcess(SYNCHRONIZE, FALSE, wait_for);
            if (before) {
                WaitForSingleObject(before, 60000);
                CloseHandle(before);
            }
        }
        SHCreateDirectoryExW(nullptr, root.c_str(), nullptr);
        ULARGE_INTEGER room = {};
        if (fetch && GetDiskFreeSpaceExW(root.c_str(), &room, nullptr, nullptr) && room.QuadPart < ROOM_NEEDED && !exists(stamp_file()))
            throw Problem{L"Precisa de uns 6 GB livres no disco e só tem " + megabytes((double)room.QuadPart) + L". Libera espaço e tenta de novo."};
        if (!updating && jarvis_is_open()) throw Problem{L"O Jarvis está aberto. Fecha ele, botão direito no ícone perto do relógio, e tenta de novo."};
        if (fetch) {
            tell(0, L"Baixando o Jarvis", L"", 0, 0.05);
            string archive = download(JARVIS_URL, 8e6);
            tell(0, L"Abrindo o pacote", root, 0.05, 0.08);
            unpack(archive, root, true);
        }
        if (closing) return;
        SetEnvironmentVariableW(L"UV_PYTHON_INSTALL_DIR", (root + L"\\tools\\python").c_str());
        SetEnvironmentVariableW(L"UV_LINK_MODE", L"copy");
        wstring uv = root + L"\\tools\\uv.exe";
        if (!exists(uv)) {
            tell(1, L"Preparando o Python", L"", 0.08, 0.11);
            unpack(download(UV_URL, 25e6), root + L"\\tools", false);
        }
        tell(1, L"Preparando o Python", L"Versão 3.12, só pro Jarvis", 0.11, 0.17);
        wstring last;
        auto listen = [&](const wstring &line) {
            last = line;
            wstring said = plain_uv(line);
            if (!said.empty()) tell_detail(said);
        };
        if (!closing && run(L"\"" + uv + L"\" venv --python 3.12 --allow-existing \"" + root + L"\\.venv\"", 9e7, listen) && !closing)
            throw Problem{L"O Python não instalou. " + last};
        tell(2, updating ? L"Trocando as peças novas" : L"Instalando as peças", updating ? L"Baixa só o que mudou" : L"É a parte mais demorada, uns 3 GB", 0.17, 0.96);
        if (!closing && run(L"\"" + uv + L"\" pip install --python \"" + root + L"\\.venv\\Scripts\\python.exe\" --only-binary :all: -r \"" + lock_file() + L"\"", updating ? 6e8 : 6e9, listen) && !closing)
            throw Problem{L"As peças não instalaram. Clica em tentar de novo, que ele continua de onde parou."};
        if (closing) return;
        CopyFileW(lock_file().c_str(), stamp_file().c_str(), FALSE);
        tell(3, L"Quase lá", L"Criando o atalho na Área de Trabalho", 0.97, 1.0);
        make_shortcut();
        tell_part(1);
        Sleep(500);
        if (!open_jarvis()) throw Problem{L"Instalou, mas não consegui abrir. Usa o atalho DXS Jarvis da Área de Trabalho."};
        std::lock_guard<std::mutex> hold(shared.lock);
        shared.mode = Mode::Done;
        shared.title = L"Prontinho";
        shared.detail = L"O Jarvis está abrindo";
    } catch (const Problem &problem) {
        note(L"ERRO: " + problem.text);
        if (updating && exists(stamp_file()) && open_jarvis(true)) ExitProcess(0);   // the pieces he had still work: tried again next time
        std::lock_guard<std::mutex> hold(shared.lock);
        shared.mode = Mode::Failed;
        shared.title = L"Deu ruim aqui";
        shared.detail = problem.text;
    }
    CoUninitialize();
}

// ── drawing ────────────────────────────────────────────────────────────
static gp::PrivateFontCollection *fonts;
static HWND window;
static double scale = 1, shown = 0, opened = 0, finished = -1, over_main = 0, over_other = 0;
static int hot = 0, pressed = 0;        // 1 close, 2 minimise, 3 the main button, 4 the other one
static bool sure = false;               // the close button was pressed once while working
static ULONGLONG began;

static gp::Color ink(double a, int r, int g, int b) { return gp::Color((BYTE)max(0.0, min(255.0, a * 255)), r, g, b); }

static gp::Color mix(gp::Color a, gp::Color b, double k) {
    auto m = [&](BYTE x, BYTE y) { return (BYTE)(x + (y - x) * k); };
    return gp::Color(m(a.GetA(), b.GetA()), m(a.GetR(), b.GetR()), m(a.GetG(), b.GetG()), m(a.GetB(), b.GetB()));
}

static double ease(double k) { k = max(0.0, min(1.0, k)); return 1 - pow(1 - k, 3); }

static void rounded(gp::GraphicsPath &path, gp::RectF r, float radius) {
    float d = radius * 2;
    path.AddArc(r.X, r.Y, d, d, 180, 90);
    path.AddArc(r.GetRight() - d, r.Y, d, d, 270, 90);
    path.AddArc(r.GetRight() - d, r.GetBottom() - d, d, d, 0, 90);
    path.AddArc(r.X, r.GetBottom() - d, d, d, 90, 90);
    path.CloseFigure();
}

static void glow(gp::Graphics &g, double x, double y, double radius, gp::Color colour) {
    gp::GraphicsPath path;
    path.AddEllipse((float)(x - radius), (float)(y - radius), (float)radius * 2, (float)radius * 2);
    gp::PathGradientBrush brush(&path);
    gp::Color none(0, colour.GetR(), colour.GetG(), colour.GetB());
    int count = 1;
    brush.SetCenterColor(colour);
    brush.SetSurroundColors(&none, &count);
    brush.SetBlendBellShape(0.75f);
    g.FillPath(&brush, &path);
}

static const wchar_t *SEMI = L"DXS Sans SemiBold", *MEDIUM = L"DXS Sans Medium", *TIGHT = L"DXS Tight ExtraBold";

// Placed by the drawn letters, so that it is centred the same way on every Windows.
static void write(gp::Graphics &g, const wstring &text, const wchar_t *family, float size, gp::RectF box, gp::Color colour, gp::StringAlignment align = gp::StringAlignmentCenter, bool wrap = false) {
    if (text.empty()) return;
    gp::FontFamily own(family, fonts), spare(L"Segoe UI");
    const gp::FontFamily *use = own.IsAvailable() ? &own : &spare;
    INT style = use->IsStyleAvailable(gp::FontStyleRegular) ? gp::FontStyleRegular : gp::FontStyleBold;
    gp::StringFormat format(gp::StringFormat::GenericTypographic());
    gp::GraphicsPath path;
    if (wrap) {
        format.SetAlignment(align);
        path.AddString(text.c_str(), -1, use, style, size, box, &format);
    } else {
        format.SetFormatFlags(gp::StringFormatFlagsNoWrap);
        gp::GraphicsPath capital;
        gp::RectF letters, tall;
        capital.AddString(L"H", -1, use, style, size, gp::PointF(0, 0), &format);
        capital.GetBounds(&tall);
        wstring fits = text;
        for (;;) {                                                    // a path is cut in its middle, its end says more
            path.Reset();
            path.AddString(fits.c_str(), -1, use, style, size, gp::PointF(0, 0), &format);
            path.GetBounds(&letters);
            if (letters.Width <= box.Width || fits.size() < 8) break;
            size_t middle = fits.size() / 2, cut = fits.find(L"...");
            if (cut == wstring::npos) fits.replace(middle - 2, 4, L"..."); else fits.erase(cut < fits.size() / 2 ? cut + 3 : cut - 1, 1);
        }
        gp::Matrix move;
        move.Translate(align == gp::StringAlignmentNear ? box.X - letters.X : box.X + (box.Width - letters.Width) / 2 - letters.X, box.Y + (box.Height - tall.Height) / 2 - tall.Y);
        path.Transform(&move);
    }
    gp::SolidBrush brush(colour);
    g.FillPath(&brush, &path);
}

// The sphere of Jarvis: points that turn, and gather into a tick at the end.
static void sphere(gp::Graphics &g, double cx, double cy, double t, double radius, double energy, double tick, gp::Color a, gp::Color b) {
    const int COUNT = 300;
    for (int i = 0; i < COUNT; i++) {
        double y = 1 - 2 * (i + 0.5) / COUNT, ring = sqrt(1 - y * y), turn = i * 2.399963 + t * (0.45 + energy * 0.8);
        double x = cos(turn) * ring, z = sin(turn) * ring, tilt = 0.38;
        double y2 = y * cos(tilt) - z * sin(tilt), z2 = y * sin(tilt) + z * cos(tilt);
        double wave = 1 + (0.035 + 0.05 * energy) * sin(t * 2.6 + y * 5 + x * 3), near_ = (z2 + 1) / 2;
        double px = cx + x * radius * wave, py = cy + y2 * radius * wave;
        if (tick > 0) {
            double k = (i % 100) / 99.0, tx, ty;
            if (k < 0.34) { double m = k / 0.34; tx = -0.46 + 0.32 * m; ty = 0.02 + 0.32 * m; }
            else { double m = (k - 0.34) / 0.66; tx = -0.14 + 0.62 * m; ty = 0.34 - 0.72 * m; }
            double spread = ((i / 100) - 1) * 3.2, go = ease(tick * 1.5 - (i % 37) / 74.0);
            px += (cx + tx * radius + spread * 0.7 - px) * go;
            py += (cy + ty * radius + spread * 0.7 - py) * go;
            near_ += (1 - near_) * go;
        }
        double size = 0.8 + 1.9 * near_;
        gp::SolidBrush dot(mix(gp::Color(40, a.GetR(), a.GetG(), a.GetB()), mix(a, b, (y + 1) / 2), 0.15 + 0.85 * near_));
        g.FillEllipse(&dot, (float)(px - size), (float)(py - size), (float)size * 2, (float)size * 2);
    }
}

struct Look { Mode mode; int step; double progress; wstring title, detail, main, other; };

static Look look() {
    std::lock_guard<std::mutex> hold(shared.lock);
    Look now{shared.mode, shared.step, shared.progress, shared.title, shared.detail, L"", L""};
    if (now.mode == Mode::Start) {
        now.title = L"Bora instalar o Jarvis";
        now.detail = L"Baixa uns 3 GB e leva de 5 a 15 minutos";
        now.main = L"Instalar";
    } else if (now.mode == Mode::Installed) {
        now.title = L"O Jarvis já está aqui";
        now.detail = root;
        now.main = L"Abrir";
        now.other = L"Instalar de novo";
    } else if (now.mode == Mode::Failed) {
        now.main = L"Tentar de novo";
        now.other = L"Ver o registro";
    }
    return now;
}

static gp::RectF spot(int which, const Look &now) {
    float mid = W / 2.0f, y = H - MARGIN - 78.0f;
    if (which == 1) return gp::RectF(W - MARGIN - 52.0f, MARGIN + 16.0f, 34, 34);
    if (which == 2) return gp::RectF(W - MARGIN - 90.0f, MARGIN + 16.0f, 34, 34);
    if (which == 3 && !now.main.empty()) return now.other.empty() ? gp::RectF(mid - 110, y, 220, 48) : gp::RectF(mid + 6, y, 200, 48);
    if (which == 4 && !now.other.empty()) return gp::RectF(mid - 206, y, 200, 48);
    return gp::RectF(-10, -10, 0, 0);
}

static void paint(gp::Graphics &g, double t) {
    Look now = look();
    const gp::Color violet(255, 139, 92, 246), blue(255, 74, 168, 255), pink(255, 236, 104, 190), red(255, 255, 92, 110);
    bool failed = now.mode == Mode::Failed, busy = now.mode == Mode::Working;
    gp::Color first = failed ? red : violet, second = failed ? gp::Color(255, 255, 150, 90) : blue;
    double tick = finished >= 0 ? (t - finished) / 0.9 : 0;

    g.SetSmoothingMode(gp::SmoothingModeAntiAlias);
    g.SetPixelOffsetMode(gp::PixelOffsetModeHalf);
    gp::RectF card((float)MARGIN, (float)MARGIN, W - MARGIN * 2.0f, H - MARGIN * 2.0f);
    for (int i = 14; i > 0; i--) {                                    // shadow
        gp::GraphicsPath soft;
        gp::RectF r = card;
        r.Inflate(i * 1.6f, i * 1.6f);
        r.Offset(0, 5);
        rounded(soft, r, 34 + i * 1.6f);
        gp::SolidBrush dark(gp::Color(7, 0, 0, 0));
        g.FillPath(&dark, &soft);
    }
    gp::GraphicsPath shape;
    rounded(shape, card, 34);
    gp::LinearGradientBrush body(card, gp::Color(250, 24, 17, 48), gp::Color(250, 9, 7, 20), gp::LinearGradientModeVertical);
    g.FillPath(&body, &shape);
    g.SetClip(&shape);
    double lively = 0.8 + 0.2 * sin(t * 0.9);
    glow(g, 150 + 60 * sin(t * 0.31), 90 + 30 * cos(t * 0.27), 260, ink(0.34 * lively, first.GetR(), first.GetG(), first.GetB()));
    glow(g, 480 + 50 * cos(t * 0.23), 150 + 40 * sin(t * 0.35), 240, ink(0.26 * lively, second.GetR(), second.GetG(), second.GetB()));
    glow(g, 310 + 120 * sin(t * 0.17), 500, 250, ink(failed ? 0.1 : 0.17, pink.GetR(), pink.GetG(), pink.GetB()));
    for (int i = 0; i < 26; i++) {                                    // dust in the light
        double x = fmod(i * 97.3 + t * (4 + i % 5), W), y = H - fmod(i * 61.7 + t * (7 + i % 7), H);
        gp::SolidBrush speck(ink(0.10 + 0.14 * (0.5 + 0.5 * sin(t * 1.4 + i)), 255, 255, 255));
        g.FillEllipse(&speck, (float)x, (float)y, 1.0f + i % 3 * 0.6f, 1.0f + i % 3 * 0.6f);
    }
    g.ResetClip();
    gp::RectF around = card;
    around.Inflate(3, 3);
    gp::LinearGradientBrush rim(around, ink(0.34, 255, 255, 255), ink(0.05, 255, 255, 255), gp::LinearGradientModeVertical);
    gp::Pen edge(&rim, 1.2f);
    g.DrawPath(&edge, &shape);

    write(g, L"DXS", TIGHT, 23, gp::RectF(MARGIN + 26.0f, MARGIN + 18.0f, 120, 30), ink(0.9, 255, 255, 255), gp::StringAlignmentNear);
    for (int which = 1; which <= 2; which++) {
        gp::RectF r = spot(which, now);
        gp::GraphicsPath round;
        rounded(round, r, 11);
        gp::SolidBrush pane(ink(hot == which ? 0.18 : 0.07, 255, which == 1 && hot == 1 ? 120 : 255, which == 1 && hot == 1 ? 130 : 255));
        g.FillPath(&pane, &round);
        gp::Pen line(ink(0.85, 255, 255, 255), 1.7f);
        line.SetStartCap(gp::LineCapRound);
        line.SetEndCap(gp::LineCapRound);
        float x = r.X + 17, y = r.Y + 17;
        if (which == 1) { g.DrawLine(&line, x - 4.5f, y - 4.5f, x + 4.5f, y + 4.5f); g.DrawLine(&line, x + 4.5f, y - 4.5f, x - 4.5f, y + 4.5f); }
        else g.DrawLine(&line, x - 5, y + 3, x + 5, y + 3);
    }

    g.SetClip(&shape);
    double cx = W / 2.0, cy = MARGIN + 142, arrive = ease(opened / 0.9);
    glow(g, cx, cy, 150, ink(0.30 * arrive, first.GetR(), first.GetG(), first.GetB()));
    sphere(g, cx, cy, t, 70 * arrive, busy ? 1 : 0.25, max(0.0, tick), mix(first, gp::Color(255, 255, 255, 255), 0.35), mix(second, gp::Color(255, 255, 255, 255), 0.35));
    if (busy || now.mode == Mode::Done || failed) {
        gp::RectF ring((float)cx - 97, (float)cy - 97, 194, 194);
        gp::Pen rail(ink(0.10, 255, 255, 255), 5);
        g.DrawEllipse(&rail, ring);
        gp::LinearGradientBrush tone(ring, first, second, gp::LinearGradientModeForwardDiagonal);
        gp::Pen done(&tone, 5);
        done.SetStartCap(gp::LineCapRound);
        done.SetEndCap(gp::LineCapRound);
        float sweep = (float)(360 * max(0.004, shown));
        g.DrawArc(&done, ring, -90, sweep);
        double tip = (-90 + sweep) * PI / 180;
        if (busy) glow(g, cx + 97 * cos(tip), cy + 97 * sin(tip), 15 + 3 * sin(t * 5), ink(0.75, 255, 255, 255));
        if (tick > 0 && tick < 1.6) {                                 // a ring of light goes out when it is done
            gp::Pen wave(ink(0.7 * (1 - tick / 1.6), 255, 255, 255), 2);
            float r = (float)(97 + 90 * ease(tick / 1.6));
            g.DrawEllipse(&wave, (float)cx - r, (float)cy - r, r * 2, r * 2);
        }
    }

    write(g, now.title, TIGHT, 31, gp::RectF(MARGIN + 20.0f, MARGIN + 250.0f, card.Width - 40, 40), gp::Color(255, 255, 255, 255));
    wstring detail = busy && sure ? L"Clica no X de novo pra parar. Depois ele continua de onde parou." : now.detail;
    write(g, detail, MEDIUM, 15, gp::RectF(MARGIN + 44.0f, MARGIN + (failed ? 298.0f : 296.0f), card.Width - 88, failed ? 64 : 26), ink(0.72, 226, 220, 245), gp::StringAlignmentCenter, failed);

    if (busy || now.mode == Mode::Done) {
        const wchar_t *names[] = {L"Jarvis", L"Python", L"Peças", L"Atalho"};
        float left = MARGIN + 76.0f, gap = (card.Width - 152) / 3, y = MARGIN + 362.0f;
        for (int i = 0; i < 4; i++) {
            bool past = now.mode == Mode::Done || i < now.step, here = busy && i == now.step;
            float x = left + gap * i;
            if (i) {
                gp::Pen link(past || here ? ink(0.75, second.GetR(), second.GetG(), second.GetB()) : ink(0.14, 255, 255, 255), 2);
                g.DrawLine(&link, x - gap + 13, y, x - 13, y);
            }
            if (here) glow(g, x, y, 21 + 4 * sin(t * 4), ink(0.8, first.GetR(), first.GetG(), first.GetB()));
            gp::SolidBrush dot(past ? second : here ? first : ink(0.16, 255, 255, 255));
            float r = here ? 7.0f : 6.0f;
            g.FillEllipse(&dot, x - r, y - r, r * 2, r * 2);
            write(g, names[i], SEMI, 13.5f, gp::RectF(x - 50, y + 13, 100, 22), ink(past || here ? 0.95 : 0.45, 255, 255, 255));
        }
        wchar_t percent[16];
        swprintf(percent, 16, L"%d%%", (int)(shown * 100 + 0.5));
        write(g, percent, SEMI, 14, gp::RectF(MARGIN + 200.0f, MARGIN + 412.0f, card.Width - 400, 24), ink(0.6, 255, 255, 255));
    }
    for (int which = 3; which <= 4; which++) {
        const wstring &text = which == 3 ? now.main : now.other;
        if (text.empty()) continue;
        gp::RectF r = spot(which, now);
        double over = which == 3 ? over_main : over_other;
        r.Inflate((float)(over * 2 - (pressed == which ? 2 : 0)), (float)(over * 1.2 - (pressed == which ? 1.4 : 0)));
        gp::GraphicsPath pill;
        g.SetClip(&shape);
        rounded(pill, r, r.Height / 2 - 0.01f);
        if (which == 3) {
            glow(g, r.X + r.Width / 2, r.Y + r.Height / 2 + 8, r.Width * 0.62, ink(0.28 + 0.22 * over, first.GetR(), first.GetG(), first.GetB()));
            gp::LinearGradientBrush fill(r, mix(first, gp::Color(255, 255, 255, 255), 0.10 * over), mix(second, gp::Color(255, 255, 255, 255), 0.10 * over), gp::LinearGradientModeHorizontal);
            g.FillPath(&fill, &pill);
            g.SetClip(&pill, gp::CombineModeIntersect);              // a light crosses it now and then
            double run = fmod(t, 3.6) / 1.1;
            if (run < 1) glow(g, r.X + r.Width * (run * 1.6 - 0.3), r.Y + r.Height / 2, 55, ink(0.42, 255, 255, 255));
            g.ResetClip();
        } else {
            gp::SolidBrush fill(ink(0.09 + 0.08 * over, 255, 255, 255));
            g.FillPath(&fill, &pill);
        }
        write(g, text, SEMI, 16.5f, r, gp::Color(255, 255, 255, 255));
    }
}

static void render() {
    RECT place;
    GetWindowRect(window, &place);
    int w = place.right - place.left, h = place.bottom - place.top;
    static HDC memory = nullptr;
    static HBITMAP bitmap = nullptr;
    static void *bits = nullptr;
    if (!memory) {
        memory = CreateCompatibleDC(nullptr);
        BITMAPINFO info = {};
        info.bmiHeader.biSize = sizeof info.bmiHeader;
        info.bmiHeader.biWidth = w;
        info.bmiHeader.biHeight = -h;
        info.bmiHeader.biPlanes = 1;
        info.bmiHeader.biBitCount = 32;
        bitmap = CreateDIBSection(memory, &info, DIB_RGB_COLORS, &bits, nullptr, 0);
        SelectObject(memory, bitmap);
    }
    gp::Bitmap canvas(w, h, w * 4, PixelFormat32bppPARGB, (BYTE *)bits);
    gp::Graphics g(&canvas);
    g.Clear(gp::Color(0, 0, 0, 0));
    g.ScaleTransform((float)scale, (float)scale);
    paint(g, (GetTickCount64() - began) / 1000.0);
    g.Flush();
    POINT zero = {0, 0};
    SIZE size = {w, h};
    BLENDFUNCTION blend = {AC_SRC_OVER, 0, (BYTE)(255 * ease(opened / 0.35)), AC_SRC_ALPHA};
    UpdateLayeredWindow(window, nullptr, nullptr, &size, memory, &zero, 0, &blend, ULW_ALPHA);
}

// ── the window ─────────────────────────────────────────────────────────
static void begin(bool fetch) {
    {
        std::lock_guard<std::mutex> hold(shared.lock);
        shared.mode = Mode::Working;
        shared.step = fetch ? 0 : 1;
        shared.progress = 0;
        shared.title = updating ? L"Atualizando o Jarvis" : L"Preparando";
        shared.detail = L"";
    }
    shown = 0;
    sure = false;
    std::thread(work, fetch).detach();
}

static void step_clock() {
    static ULONGLONG last = GetTickCount64();
    ULONGLONG now = GetTickCount64();
    double dt = min(0.1, (now - last) / 1000.0), goal;
    last = now;
    opened += dt;
    Mode mode;
    {
        std::lock_guard<std::mutex> hold(shared.lock);
        IO_COUNTERS io;
        if (shared.child && shared.expected > 0 && GetProcessIoCounters(shared.child, &io)) {
            double part = 1 - exp(-1.9 * (double)io.WriteTransferCount / shared.expected);   // it slows down instead of stopping at a wrong guess
            shared.progress = max(shared.progress, shared.from + (shared.to - shared.from) * part);
        }
        goal = shared.progress;
        mode = shared.mode;
    }
    shown += (goal - shown) * (1 - exp(-dt * 5));
    over_main += ((hot == 3) - over_main) * (1 - exp(-dt * 14));
    over_other += ((hot == 4) - over_other) * (1 - exp(-dt * 14));
    double t = (now - began) / 1000.0;
    if (mode == Mode::Done && finished < 0) finished = t;
    if (finished >= 0 && t - finished > 3.4) DestroyWindow(window);
}

static int spot_at(LPARAM where) {
    float x = (float)(GET_X_LPARAM(where) / scale), y = (float)(GET_Y_LPARAM(where) / scale);
    Look now = look();
    for (int which = 1; which <= 4; which++) if (spot(which, now).Contains(x, y)) return which;
    return 0;
}

static void press(int which) {
    Mode mode;
    {
        std::lock_guard<std::mutex> hold(shared.lock);
        mode = shared.mode;
    }
    if (which == 2) ShowWindow(window, SW_MINIMIZE);
    if (which == 1) {
        if (mode != Mode::Working || sure) DestroyWindow(window);
        sure = true;
    }
    if (which == 3 && mode == Mode::Start) begin(true);
    if (which == 3 && mode == Mode::Failed) begin(!updating);
    if (which == 3 && mode == Mode::Installed) {
        if (!packages_ready()) begin(false);
        else if (open_jarvis()) DestroyWindow(window);
    }
    if (which == 4 && mode == Mode::Installed) begin(true);
    if (which == 4 && mode == Mode::Failed) ShellExecuteW(nullptr, L"open", log_path().c_str(), nullptr, nullptr, SW_SHOWNORMAL);
}

static LRESULT CALLBACK on_message(HWND handle, UINT message, WPARAM w, LPARAM l) {
    switch (message) {
    case WM_TIMER:
        step_clock();
        if (IsWindow(handle) && !IsIconic(handle)) render();
        return 0;
    case WM_MOUSEMOVE: {
        TRACKMOUSEEVENT track = {sizeof track, TME_LEAVE, handle, 0};
        TrackMouseEvent(&track);
        hot = spot_at(l);
        SetCursor(LoadCursorW(nullptr, hot ? IDC_HAND : IDC_ARROW));
        return 0;
    }
    case WM_MOUSELEAVE:
        hot = 0;
        return 0;
    case WM_LBUTTONDOWN:
        pressed = spot_at(l);
        if (!pressed) {                                              // any empty place moves the window
            ReleaseCapture();
            SendMessageW(handle, WM_NCLBUTTONDOWN, HTCAPTION, 0);
        }
        return 0;
    case WM_LBUTTONUP: {
        int which = spot_at(l);
        bool same = which && which == pressed;
        pressed = 0;
        if (same) press(which);
        return 0;
    }
    case WM_KEYDOWN:
        if (w == VK_RETURN && !(l & (1 << 30))) press(3);
        if (w == VK_ESCAPE && !(l & (1 << 30))) press(1);
        return 0;
    case WM_CLOSE:
        press(1);
        return 0;
    case WM_DESTROY:
        closing = true;
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcW(handle, message, w, l);
}

static void load_font(int id) {
    HRSRC found = FindResourceW(nullptr, MAKEINTRESOURCEW(id), RT_RCDATA);
    if (found) fonts->AddMemoryFont(LockResource(LoadResource(nullptr, found)), (INT)SizeofResource(nullptr, found));
}

static wstring environment(const wchar_t *name) {
    wchar_t text[1024];
    DWORD size = GetEnvironmentVariableW(name, text, 1024);
    return size && size < 1024 ? wstring(text, size) : L"";
}

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE, PWSTR, int) {
    wchar_t self[MAX_PATH];
    GetModuleFileNameW(nullptr, self, MAX_PATH);
    wstring beside = wstring(self).substr(0, wstring(self).find_last_of(L'\\'));
    bool part_of_jarvis = exists(beside + L"\\src\\desktop_app");
    root = part_of_jarvis ? beside : environment(L"USERPROFILE") + L"\\DXS-Jarvis";
#ifdef TESTE   // the test build takes everything from a local server
    static wstring jarvis_url = environment(L"DXS_TESTE_JARVIS"), uv_url = environment(L"DXS_TESTE_UV");
    if (!jarvis_url.empty()) JARVIS_URL = jarvis_url.c_str();
    if (!uv_url.empty()) UV_URL = uv_url.c_str();
#endif
    int count = 0;
    PWSTR *arguments = CommandLineToArgvW(GetCommandLineW(), &count);
    for (int i = 1; i < count; i++) {
        if (!lstrcmpW(arguments[i], L"--atualizar")) updating = part_of_jarvis;
        if (!lstrcmpW(arguments[i], L"--espera") && i + 1 < count) wait_for = _wtoi(arguments[i + 1]);
    }
    LocalFree(arguments);
    if (part_of_jarvis && !updating && packages_ready()) return open_jarvis() ? 0 : 1;

    HANDLE only = CreateMutexW(nullptr, TRUE, L"DXSJarvisInstalador");
    if (GetLastError() == ERROR_ALREADY_EXISTS) {
        HWND other = FindWindowW(L"DXSInstalador", nullptr);
        if (other) SetForegroundWindow(other);
        return 0;
    }
    job = CreateJobObjectW(nullptr, nullptr);
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION limits = {};
    limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;   // closing the window stops what it started
    SetInformationJobObject(job, JobObjectExtendedLimitInformation, &limits, sizeof limits);

    gp::GdiplusStartupInput input;
    ULONG_PTR token;
    gp::GdiplusStartup(&token, &input, nullptr);
    fonts = new gp::PrivateFontCollection();
    for (int id = 101; id <= 103; id++) load_font(id);

    HDC screen = GetDC(nullptr);
    scale = GetDeviceCaps(screen, LOGPIXELSX) / 96.0;
    ReleaseDC(nullptr, screen);
    RECT desk;
    SystemParametersInfoW(SPI_GETWORKAREA, 0, &desk, 0);
    int w = (int)(W * scale), h = (int)(H * scale);
    WNDCLASSW kind = {};
    kind.lpfnWndProc = on_message;
    kind.hInstance = instance;
    kind.lpszClassName = L"DXSInstalador";
    kind.hIcon = LoadIconW(instance, MAKEINTRESOURCEW(1));
    RegisterClassW(&kind);
    began = GetTickCount64();
    window = CreateWindowExW(WS_EX_LAYERED | WS_EX_APPWINDOW, L"DXSInstalador", L"DXS Jarvis", WS_POPUP | WS_MINIMIZEBOX | WS_SYSMENU,
                             (desk.left + desk.right - w) / 2, (desk.top + desk.bottom - h) / 2, w, h, nullptr, nullptr, instance, nullptr);
    if (part_of_jarvis) begin(false);
    else if (exists(pythonw()) && exists(root + L"\\scripts\\dxs_launch.pyw")) shared.mode = Mode::Installed;
    render();
    ShowWindow(window, SW_SHOW);
    SetForegroundWindow(window);
    SetTimer(window, 1, 33, nullptr);
    MSG message;
    while (GetMessageW(&message, nullptr, 0, 0) > 0) {
        TranslateMessage(&message);
        DispatchMessageW(&message);
    }
    CloseHandle(job);
    CloseHandle(only);
    ExitProcess(0);                                                  // a download may still be waiting for the network
}
