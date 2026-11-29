#include <windows.h>
#include <filesystem>
#include <string>
int WINAPI wWinMain(HINSTANCE, HINSTANCE, PWSTR arguments, int) {
    wchar_t path[32768]; GetModuleFileNameW(nullptr, path, 32768);
    auto root = std::filesystem::path(path).parent_path();
    auto python = root / L"runtime/python/pythonw.exe";
    if (!std::filesystem::exists(python)) python = root / L"runtime/python/Scripts/pythonw.exe";
    auto script = root / L"app/desktop.py";
    std::wstring command = L"\"" + python.wstring() + L"\" \"" + script.wstring() + L"\"";
    if(arguments && *arguments) command += L" " + std::wstring(arguments);
    STARTUPINFOW si{sizeof(si)}; PROCESS_INFORMATION pi{};
    if (!CreateProcessW(nullptr, command.data(), nullptr, nullptr, FALSE, CREATE_NO_WINDOW, nullptr, root.c_str(), &si, &pi)) {
        MessageBoxW(nullptr, L"Run app/scripts/setup.ps1 first. The private Python runtime is missing.", L"CyShaderForge", MB_ICONERROR);
        return 1;
    }
    CloseHandle(pi.hThread);
    WaitForSingleObject(pi.hProcess,INFINITE);
    DWORD result=1; GetExitCodeProcess(pi.hProcess,&result); CloseHandle(pi.hProcess);
    if(result) MessageBoxW(nullptr,L"The interface could not start. See the CyShaderForge logs in Local AppData (or data/logs in a source checkout).",L"CyShaderForge",MB_ICONERROR);
    return static_cast<int>(result);
}
