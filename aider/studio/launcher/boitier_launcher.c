#ifndef UNICODE
#define UNICODE 1
#endif
#ifndef _UNICODE
#define _UNICODE 1
#endif
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <shobjidl.h>
#include <wchar.h>

#define PATH_BUF_LEN 4096
#define CMD_BUF_LEN  8192

static BOOL file_exists_w(const wchar_t *path) {
    DWORD attr = GetFileAttributesW(path);
    return (attr != INVALID_FILE_ATTRIBUTES) && !(attr & FILE_ATTRIBUTE_DIRECTORY);
}

static BOOL run_command_wait(
    const wchar_t *cmd_line,
    const wchar_t *work_dir,
    BOOL hidden,
    DWORD timeout_ms,
    DWORD *out_exit_code
) {
    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    wchar_t mutable_cmd[CMD_BUF_LEN];
    DWORD flags = hidden ? CREATE_NO_WINDOW : 0;

    ZeroMemory(&si, sizeof(si));
    si.cb = sizeof(si);
    if (hidden) {
        si.dwFlags = STARTF_USESHOWWINDOW;
        si.wShowWindow = SW_HIDE;
    }
    ZeroMemory(&pi, sizeof(pi));

    wcsncpy(mutable_cmd, cmd_line, CMD_BUF_LEN - 1);
    mutable_cmd[CMD_BUF_LEN - 1] = L'\0';

    if (!CreateProcessW(
            NULL,
            mutable_cmd,
            NULL,
            NULL,
            FALSE,
            flags,
            NULL,
            work_dir,
            &si,
            &pi)) {
        return FALSE;
    }

    WaitForSingleObject(pi.hProcess, timeout_ms);
    if (out_exit_code) {
        *out_exit_code = 1;
        GetExitCodeProcess(pi.hProcess, out_exit_code);
    }
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return TRUE;
}

static BOOL spawn_detached_gui(const wchar_t *cmd_line, const wchar_t *work_dir) {
    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    wchar_t mutable_cmd[CMD_BUF_LEN];

    ZeroMemory(&si, sizeof(si));
    si.cb = sizeof(si);
    si.dwFlags = STARTF_USESHOWWINDOW;
    si.wShowWindow = SW_HIDE;
    ZeroMemory(&pi, sizeof(pi));

    wcsncpy(mutable_cmd, cmd_line, CMD_BUF_LEN - 1);
    mutable_cmd[CMD_BUF_LEN - 1] = L'\0';

    if (!CreateProcessW(
            NULL,
            mutable_cmd,
            NULL,
            NULL,
            FALSE,
            CREATE_NO_WINDOW | DETACHED_PROCESS,
            NULL,
            work_dir,
            &si,
            &pi)) {
        return FALSE;
    }

    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return TRUE;
}

static void save_install_dir_marker(const wchar_t *app_dir) {
    wchar_t user_profile[PATH_BUF_LEN];
    wchar_t cfg_dir[PATH_BUF_LEN];
    wchar_t marker_path[PATH_BUF_LEN];
    char utf8_buf[PATH_BUF_LEN * 3];

    DWORD n = GetEnvironmentVariableW(L"USERPROFILE", user_profile, PATH_BUF_LEN);
    if (n == 0 || n >= PATH_BUF_LEN) {
        return;
    }
    _snwprintf(cfg_dir, PATH_BUF_LEN - 1, L"%s\\.boitier-code", user_profile);
    cfg_dir[PATH_BUF_LEN - 1] = L'\0';
    CreateDirectoryW(cfg_dir, NULL);

    _snwprintf(marker_path, PATH_BUF_LEN - 1, L"%s\\install_dir.txt", cfg_dir);
    marker_path[PATH_BUF_LEN - 1] = L'\0';

    int bytes = WideCharToMultiByte(
        CP_UTF8, 0, app_dir, -1, utf8_buf, (int)sizeof(utf8_buf), NULL, NULL
    );
    if (bytes <= 1) {
        return;
    }

    HANDLE hf = CreateFileW(
        marker_path, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL
    );
    if (hf != INVALID_HANDLE_VALUE) {
        DWORD written = 0;
        WriteFile(hf, utf8_buf, (DWORD)(bytes - 1), &written, NULL);
        CloseHandle(hf);
    }
}

static BOOL load_install_dir_marker(wchar_t *out_dir, size_t max_len) {
    wchar_t user_profile[PATH_BUF_LEN];
    wchar_t marker_path[PATH_BUF_LEN];
    char utf8_buf[PATH_BUF_LEN * 3];

    DWORD n = GetEnvironmentVariableW(L"USERPROFILE", user_profile, PATH_BUF_LEN);
    if (n == 0 || n >= PATH_BUF_LEN) {
        return FALSE;
    }
    _snwprintf(
        marker_path, PATH_BUF_LEN - 1, L"%s\\.boitier-code\\install_dir.txt", user_profile
    );
    marker_path[PATH_BUF_LEN - 1] = L'\0';

    HANDLE hf = CreateFileW(
        marker_path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL
    );
    if (hf == INVALID_HANDLE_VALUE) {
        return FALSE;
    }
    DWORD read_bytes = 0;
    BOOL ok = ReadFile(hf, utf8_buf, (DWORD)(sizeof(utf8_buf) - 1), &read_bytes, NULL);
    CloseHandle(hf);
    if (!ok || read_bytes == 0) {
        return FALSE;
    }
    utf8_buf[read_bytes] = '\0';
    while (read_bytes > 0 &&
           (utf8_buf[read_bytes - 1] == '\r' ||
            utf8_buf[read_bytes - 1] == '\n' ||
            utf8_buf[read_bytes - 1] == ' ')) {
        utf8_buf[--read_bytes] = '\0';
    }

    int wlen = MultiByteToWideChar(CP_UTF8, 0, utf8_buf, -1, out_dir, (int)max_len);
    return wlen > 1;
}

static BOOL test_python_candidate(const wchar_t *console_prefix, const wchar_t *work_dir) {
    wchar_t test_cmd[CMD_BUF_LEN];
    DWORD code = 1;
    _snwprintf(
        test_cmd,
        CMD_BUF_LEN - 1,
        L"%s -c \"import sys; sys.exit(0 if sys.version_info[0]>=3 else 1)\"",
        console_prefix
    );
    test_cmd[CMD_BUF_LEN - 1] = L'\0';
    return run_command_wait(test_cmd, work_dir, TRUE, 10000, &code) && (code == 0);
}

static BOOL detect_python(
    const wchar_t *work_dir,
    wchar_t *out_console,
    wchar_t *out_gui,
    size_t buf_len
) {
    if (test_python_candidate(L"python", work_dir)) {
        wcsncpy(out_console, L"python", buf_len - 1);
        if (test_python_candidate(L"pythonw", work_dir)) {
            wcsncpy(out_gui, L"pythonw", buf_len - 1);
        } else {
            wcsncpy(out_gui, L"python", buf_len - 1);
        }
        return TRUE;
    }

    if (test_python_candidate(L"py -3", work_dir)) {
        wcsncpy(out_console, L"py -3", buf_len - 1);
        if (test_python_candidate(L"pyw -3", work_dir)) {
            wcsncpy(out_gui, L"pyw -3", buf_len - 1);
        } else {
            wcsncpy(out_gui, L"py -3", buf_len - 1);
        }
        return TRUE;
    }

    const wchar_t *env_vars[] = {L"LOCALAPPDATA", L"ProgramFiles", L"ProgramFiles(x86)"};
    const wchar_t *vers[] = {L"Python313", L"Python312", L"Python311", L"Python310"};
    wchar_t root[PATH_BUF_LEN];
    wchar_t py_exe[PATH_BUF_LEN];
    wchar_t pyw_exe[PATH_BUF_LEN];

    for (int e = 0; e < 3; e++) {
        DWORD n = GetEnvironmentVariableW(env_vars[e], root, PATH_BUF_LEN);
        if (n == 0 || n >= PATH_BUF_LEN) {
            continue;
        }
        for (int v = 0; v < 4; v++) {
            if (e == 0) {
                _snwprintf(
                    py_exe, PATH_BUF_LEN - 1, L"%s\\Programs\\Python\\%s\\python.exe", root, vers[v]
                );
                _snwprintf(
                    pyw_exe,
                    PATH_BUF_LEN - 1,
                    L"%s\\Programs\\Python\\%s\\pythonw.exe",
                    root,
                    vers[v]
                );
            } else {
                _snwprintf(py_exe, PATH_BUF_LEN - 1, L"%s\\%s\\python.exe", root, vers[v]);
                _snwprintf(pyw_exe, PATH_BUF_LEN - 1, L"%s\\%s\\pythonw.exe", root, vers[v]);
            }
            py_exe[PATH_BUF_LEN - 1] = L'\0';
            pyw_exe[PATH_BUF_LEN - 1] = L'\0';

            if (file_exists_w(py_exe)) {
                _snwprintf(out_console, buf_len - 1, L"\"%s\"", py_exe);
                if (file_exists_w(pyw_exe)) {
                    _snwprintf(out_gui, buf_len - 1, L"\"%s\"", pyw_exe);
                } else {
                    _snwprintf(out_gui, buf_len - 1, L"\"%s\"", py_exe);
                }
                if (test_python_candidate(out_console, work_dir)) {
                    return TRUE;
                }
            }
        }
    }
    return FALSE;
}

int WINAPI wWinMain(HINSTANCE hInstance, HINSTANCE hPrevInstance, PWSTR lpCmdLine, int nCmdShow) {
    (void)hInstance;
    (void)hPrevInstance;
    (void)nCmdShow;

    SetCurrentProcessExplicitAppUserModelID(L"BoitierCode.Desktop.App");

    wchar_t exe_path[PATH_BUF_LEN];
    wchar_t app_dir[PATH_BUF_LEN];
    wchar_t studio_py[PATH_BUF_LEN];

    DWORD len = GetModuleFileNameW(NULL, exe_path, PATH_BUF_LEN);
    if (len == 0 || len >= PATH_BUF_LEN) {
        return 1;
    }

    wcsncpy(app_dir, exe_path, PATH_BUF_LEN - 1);
    app_dir[PATH_BUF_LEN - 1] = L'\0';
    wchar_t *last_sep = wcsrchr(app_dir, L'\\');
    if (last_sep) {
        *last_sep = L'\0';
    }

    _snwprintf(studio_py, PATH_BUF_LEN - 1, L"%s\\studio.py", app_dir);
    studio_py[PATH_BUF_LEN - 1] = L'\0';

    if (file_exists_w(studio_py)) {
        save_install_dir_marker(app_dir);
    } else {
        wchar_t saved_dir[PATH_BUF_LEN];
        if (load_install_dir_marker(saved_dir, PATH_BUF_LEN)) {
            _snwprintf(studio_py, PATH_BUF_LEN - 1, L"%s\\studio.py", saved_dir);
            studio_py[PATH_BUF_LEN - 1] = L'\0';
            if (file_exists_w(studio_py)) {
                wcsncpy(app_dir, saved_dir, PATH_BUF_LEN - 1);
                app_dir[PATH_BUF_LEN - 1] = L'\0';
            }
        }
    }

    if (!file_exists_w(studio_py)) {
        MessageBoxW(
            NULL,
            L"Le fichier principal studio.py est introuvable.\n\n"
            L"Laissez BOITIER-CODE.exe dans son dossier complet (à côté de studio.py).\n"
            L"Pour avoir l'icône sur votre Bureau Windows, lancez une fois "
            L"« Creer_Raccourci_Bureau.bat » ou faites un clic droit sur "
            L"BOITIER-CODE.exe > Envoyer vers > Bureau (créer un raccourci).",
            L"BOITIER-CODE",
            MB_OK | MB_ICONWARNING
        );
        return 1;
    }

    wchar_t py_console[PATH_BUF_LEN] = {0};
    wchar_t py_gui[PATH_BUF_LEN] = {0};
    if (!detect_python(app_dir, py_console, py_gui, PATH_BUF_LEN)) {
        MessageBoxW(
            NULL,
            L"Python 3 n'a pas été détecté sur cet ordinateur.\n\n"
            L"Installez Python 3.12 depuis https://www.python.org/downloads/\n"
            L"en cochant la case « Add Python to PATH », puis relancez BOITIER-CODE.exe.",
            L"BOITIER-CODE — Python requis",
            MB_OK | MB_ICONINFORMATION
        );
        return 1;
    }

    wchar_t check_deps_cmd[CMD_BUF_LEN];
    DWORD deps_code = 1;
    _snwprintf(
        check_deps_cmd, CMD_BUF_LEN - 1, L"%s -c \"import litellm, git\"", py_console
    );
    check_deps_cmd[CMD_BUF_LEN - 1] = L'\0';

    if (!run_command_wait(check_deps_cmd, app_dir, TRUE, 20000, &deps_code) || deps_code != 0) {
        wchar_t setup_cmd[CMD_BUF_LEN];
        DWORD setup_code = 1;
        _snwprintf(
            setup_cmd,
            CMD_BUF_LEN - 1,
            L"cmd.exe /c \"chcp 65001 >nul & title Installation initiale de BOITIER-CODE & "
            L"echo ============================================================== & "
            L"echo   Premiere utilisation sur cet ordinateur : & "
            L"echo   Installation automatique des composants internes... & "
            L"echo   (Cette operation n'a lieu qu'une seule fois, patientez...) & "
            L"echo ============================================================== & "
            L"%s -m pip install --no-cache-dir --disable-pip-version-check -e \"%s\"\"",
            py_console,
            app_dir
        );
        setup_cmd[CMD_BUF_LEN - 1] = L'\0';

        if (!run_command_wait(setup_cmd, app_dir, FALSE, INFINITE, &setup_code) || setup_code != 0) {
            MessageBoxW(
                NULL,
                L"L'installation initiale des composants n'a pas pu se terminer.\n"
                L"Vérifiez votre connexion Internet puis relancez BOITIER-CODE.exe.",
                L"BOITIER-CODE",
                MB_OK | MB_ICONERROR
            );
            return 1;
        }
    }

    wchar_t launch_cmd[CMD_BUF_LEN];
    if (lpCmdLine && lpCmdLine[0] != L'\0') {
        _snwprintf(
            launch_cmd, CMD_BUF_LEN - 1, L"%s \"%s\" %s", py_gui, studio_py, lpCmdLine
        );
    } else {
        _snwprintf(launch_cmd, CMD_BUF_LEN - 1, L"%s \"%s\"", py_gui, studio_py);
    }
    launch_cmd[CMD_BUF_LEN - 1] = L'\0';

    if (!spawn_detached_gui(launch_cmd, app_dir)) {
        MessageBoxW(
            NULL,
            L"Impossible de démarrer le moteur local de BOITIER-CODE.",
            L"BOITIER-CODE",
            MB_OK | MB_ICONERROR
        );
        return 1;
    }

    return 0;
}
