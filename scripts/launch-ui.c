#include <windows.h>
#include <wchar.h>

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE previous, PWSTR arguments, int show) {
    wchar_t directory[MAX_PATH];
    wchar_t powershell[MAX_PATH];
    wchar_t command[2 * MAX_PATH + 100];
    DWORD size = GetModuleFileNameW(NULL, directory, MAX_PATH);
    if (size && size < MAX_PATH && GetSystemDirectoryW(powershell, MAX_PATH) < MAX_PATH - 48) {
        *wcsrchr(directory, L'\\') = L'\0';
        wcscat(powershell, L"\\WindowsPowerShell\\v1.0\\powershell.exe");
        swprintf(command, sizeof(command) / sizeof(*command),
                 L"\"%ls\" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File \"%ls\\scripts\\ui.ps1\"",
                 powershell, directory);
        STARTUPINFOW startup = { sizeof(startup) };
        PROCESS_INFORMATION process;
        if (CreateProcessW(powershell, command, NULL, NULL, FALSE, CREATE_NO_WINDOW, NULL,
                           directory, &startup, &process)) {
            CloseHandle(process.hThread);
            CloseHandle(process.hProcess);
            return 0;
        }
    }
    MessageBoxW(NULL, L"Windows PowerShell could not start.", L"specfloor", MB_OK | MB_ICONERROR);
    return 1;
}
