#define UNICODE
#define _UNICODE
#include <windows.h>
#include <shellapi.h>
#include <wchar.h>
/* This small bridge has the MSIX identity. No PATH search and no command shell. */
static WCHAR dir[32768], interpreter[32768], config[32768], line[32768], script[32768];
static BOOL append(WCHAR *out, const WCHAR *value){
    if (wcslen(out)+wcslen(value)>=32767) return FALSE;
    lstrcatW(out,value);
    return TRUE;
}
static BOOL start(int argc, WCHAR **argv, BOOL check){
    DWORD n=GetModuleFileNameW(NULL,dir,32768);
    if(!n || n>=32768 || !wcsrchr(dir,L'\\'))return FALSE;
    wcsrchr(dir,L'\\')[1]=0;
    if (!append(config,dir) || !append(config,L"python.path") ||
        !append(script,dir) || !append(script,L"Start.pyw"))return FALSE;
    HANDLE f=CreateFileW(config,GENERIC_READ,FILE_SHARE_READ,NULL,OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,NULL);
    if(f==INVALID_HANDLE_VALUE)return FALSE;
    DWORD bytes=0;
    BOOL ok=ReadFile(f,interpreter,sizeof(interpreter)-2,&bytes,NULL);
    CloseHandle(f);
    if(!ok || bytes<10 || bytes!=2*wcslen(interpreter) || interpreter[1]!=L':' ||
       interpreter[2]!=L'\\' || wcschr(interpreter,L'"') || !wcsrchr(interpreter,L'\\') ||
       _wcsicmp(wcsrchr(interpreter,L'\\')+1,L"pythonw.exe") ||
       GetFileAttributesW(interpreter)==INVALID_FILE_ATTRIBUTES ||
       GetFileAttributesW(script)==INVALID_FILE_ATTRIBUTES)return FALSE;
    if(check)return TRUE;
    if(argc<1 || argc>2)return FALSE;
    if(!append(line,L"\"") || !append(line,interpreter) || !append(line,L"\" -B \"") ||
       !append(line,script) || !append(line,L"\""))return FALSE;
    if(argc==2){
        const WCHAR *arg=argv[1];
        if(wcslen(arg)<3 || wcschr(arg,L'"') || arg[wcslen(arg)-1]==L'\\' ||
           !((arg[1]==L':' && arg[2]==L'\\') || (arg[0]==L'\\' && arg[1]==L'\\')))return FALSE;
        if(!append(line,L" \"") || !append(line,arg) || !append(line,L"\""))return FALSE;
    }
    static STARTUPINFOW si;
    static PROCESS_INFORMATION pi;
    si.cb=sizeof(si);
    if(!CreateProcessW(interpreter,line,NULL,NULL,FALSE,0,NULL,dir,&si,&pi))return FALSE;
    CloseHandle(pi.hThread); CloseHandle(pi.hProcess);
    return TRUE;
}
void WINAPI Entry(void){
    int argc=0;
    WCHAR **args=CommandLineToArgvW(GetCommandLineW(),&argc);
    BOOL check=args && argc==2 && lstrcmpW(args[1],L"--check")==0;
    BOOL ok=args && start(argc,args,check);
    if(!check && !ok) MessageBoxW(NULL,L"Не удалось запустить приложение. Откройте Install.cmd в папке «След».",L"След",MB_ICONERROR);
    ExitProcess(ok?0:1);
}
