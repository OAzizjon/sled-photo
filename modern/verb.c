/* Stateless Explorer command for Sled. No registry or network operations. */
#define COBJMACROS
#define UNICODE
#define _UNICODE
#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0A00
#endif
#include <windows.h>
#include <shobjidl.h>
#include <wchar.h>
#include <string.h>

static const CLSID clsid_sled = {
    0x793622e8, 0x9d78, 0x4b83, {0xba,0x8d,0x25,0x62,0x22,0xf1,0x50,0x6e}
};
static HMODULE module;
static volatile LONG references;

BOOL WINAPI DllMain(HINSTANCE handle, DWORD reason, LPVOID reserved)
{
    (void)reserved;
    if (reason == DLL_PROCESS_ATTACH) module = handle;
    return TRUE;
}

/* Construct an absolute sibling path, independent of the caller's directory. */
static HRESULT sibling(const WCHAR *name, WCHAR **result)
{
    if (!result) return E_POINTER;
    *result = NULL;
    const DWORD capacity = 32768;
    WCHAR *path = CoTaskMemAlloc(capacity * sizeof(WCHAR));
    if (!path) return E_OUTOFMEMORY;
    DWORD n = GetModuleFileNameW(module, path, capacity);
    if (!n || n >= capacity) {
        HRESULT hr = HRESULT_FROM_WIN32(n ? ERROR_FILENAME_EXCED_RANGE : GetLastError());
        CoTaskMemFree(path);
        return hr;
    }
    WCHAR *slash = wcsrchr(path, L'\\');
    size_t len = wcslen(name) + 1;
    if (!slash || (size_t)(slash + 1 - path) + len > capacity) {
        CoTaskMemFree(path);
        return HRESULT_FROM_WIN32(ERROR_FILENAME_EXCED_RANGE);
    }
    memcpy(slash + 1, name, len * sizeof(WCHAR));
    *result = path;
    return S_OK;
}

static BOOL supported(const WCHAR *path)
{
    static const WCHAR *const extensions[] = {
        L".jpeg", L".jpg", L".jpe", L".png", L".avif", L".bmp", L".webp",
        L".tif", L".tiff", L".gif", L".jp2", L".heic", L".heif", L".jfif"
    };
    if (!path || wcschr(path, L'"')) return FALSE;
    if (!((path[0] == L'\\' && path[1] == L'\\') ||
          (path[0] && path[1] == L':' && path[2] == L'\\'))) return FALSE;
    const WCHAR *ext = wcsrchr(path, L'.');
    if (ext) {
        for (size_t i = 0; i < ARRAYSIZE(extensions); ++i)
            if (!_wcsicmp(ext, extensions[i])) return TRUE;
    }
    return FALSE;
}

/* Used both for visibility and for validation at the point of invocation. */
static HRESULT selection(IShellItemArray *items, WCHAR **path)
{
    *path = NULL;
    DWORD count = 0;
    if (!items || FAILED(IShellItemArray_GetCount(items, &count)) || count != 1)
        return E_INVALIDARG;
    IShellItem *item = NULL;
    HRESULT hr = IShellItemArray_GetItemAt(items, 0, &item);
    if (FAILED(hr)) return hr;
    if (!item) return E_INVALIDARG;
    SFGAOF flags = 0;
    hr = IShellItem_GetAttributes(item, SFGAO_FILESYSTEM | SFGAO_FOLDER, &flags);
    if (SUCCEEDED(hr)) {
        if ((flags & SFGAO_FILESYSTEM) && !(flags & SFGAO_FOLDER))
            hr = IShellItem_GetDisplayName(item, SIGDN_FILESYSPATH, path);
        else
            hr = E_INVALIDARG;
    }
    IShellItem_Release(item);
    if (FAILED(hr) || !supported(*path)) {
        CoTaskMemFree(*path);
        *path = NULL;
        return FAILED(hr) ? hr : E_INVALIDARG;
    }
    return S_OK;
}

/* There is no per-selection state. Both COM singletons live with the module. */
static ULONG STDMETHODCALLTYPE cmd_add(IExplorerCommand *self)
{
    (void)self;
    return InterlockedIncrement(&references);
}
static ULONG STDMETHODCALLTYPE cmd_release(IExplorerCommand *self)
{
    (void)self;
    return InterlockedDecrement(&references);
}
static HRESULT STDMETHODCALLTYPE cmd_query(IExplorerCommand *self, REFIID id, void **out)
{
    if (!out) return E_POINTER;
    *out = NULL;
    if (!IsEqualIID(id, &IID_IUnknown) && !IsEqualIID(id, &IID_IExplorerCommand))
        return E_NOINTERFACE;
    cmd_add(self);
    *out = self;
    return S_OK;
}
static HRESULT STDMETHODCALLTYPE title(IExplorerCommand *self, IShellItemArray *items, LPWSTR *out)
{
    (void)self; (void)items;
    if (!out) return E_POINTER;
    static const WCHAR text[] = L"Отследить фото";
    *out = CoTaskMemAlloc(sizeof(text));
    if (!*out) return E_OUTOFMEMORY;
    memcpy(*out, text, sizeof(text));
    return S_OK;
}
static HRESULT STDMETHODCALLTYPE icon(IExplorerCommand *self, IShellItemArray *items, LPWSTR *out)
{
    (void)self; (void)items;
    return sibling(L"sled.ico,0", out);
}
static HRESULT STDMETHODCALLTYPE tooltip(IExplorerCommand *self, IShellItemArray *items, LPWSTR *out)
{
    (void)self; (void)items;
    if (!out) return E_POINTER;
    *out = NULL;
    return E_NOTIMPL;
}
static HRESULT STDMETHODCALLTYPE canonical(IExplorerCommand *self, GUID *out)
{
    (void)self;
    if (!out) return E_POINTER;
    *out = clsid_sled;
    return S_OK;
}
static HRESULT STDMETHODCALLTYPE state(IExplorerCommand *self, IShellItemArray *items,
                                       BOOL allow_slow, EXPCMDSTATE *out)
{
    (void)self; (void)allow_slow;
    if (!out) return E_POINTER;
    WCHAR *path = NULL;
    *out = SUCCEEDED(selection(items, &path)) ? ECS_ENABLED : ECS_HIDDEN;
    CoTaskMemFree(path);
    return S_OK;
}

static HRESULT launch(WCHAR *exe, const WCHAR *file)
{
    /* Neither argument can contain a quote or end in a backslash. */
    size_t a = wcslen(exe), b = wcslen(file);
    if (a + b + 6 > 32767) return HRESULT_FROM_WIN32(ERROR_FILENAME_EXCED_RANGE);
    WCHAR *line = CoTaskMemAlloc((a + b + 6) * sizeof(WCHAR));
    if (!line) return E_OUTOFMEMORY;
    line[0] = L'"';
    memcpy(line + 1, exe, a * sizeof(WCHAR));
    memcpy(line + 1 + a, L"\" \"", 3 * sizeof(WCHAR));
    memcpy(line + 4 + a, file, b * sizeof(WCHAR));
    line[a + b + 4] = L'"';
    line[a + b + 5] = 0;
    STARTUPINFOW si = {0};
    PROCESS_INFORMATION pi = {0};
    si.cb = sizeof(si);
    HRESULT hr = S_OK;
    if (CreateProcessW(exe, line, NULL, NULL, FALSE, 0, NULL, NULL, &si, &pi)) {
        CloseHandle(pi.hThread);
        CloseHandle(pi.hProcess);
    } else {
        hr = HRESULT_FROM_WIN32(GetLastError());
    }
    CoTaskMemFree(line);
    return hr;
}
static HRESULT STDMETHODCALLTYPE invoke(IExplorerCommand *self, IShellItemArray *items,
                                        IBindCtx *context)
{
    (void)self; (void)context;
    WCHAR *path = NULL, *exe = NULL;
    HRESULT hr = selection(items, &path);
    if (FAILED(hr)) return hr;
    hr = sibling(L"Sled.exe", &exe);
    if (SUCCEEDED(hr)) hr = launch(exe, path);
    CoTaskMemFree(exe);
    CoTaskMemFree(path);
    return hr;
}
static HRESULT STDMETHODCALLTYPE flags(IExplorerCommand *self, EXPCMDFLAGS *out)
{
    (void)self;
    if (!out) return E_POINTER;
    *out = ECF_DEFAULT;
    return S_OK;
}
static HRESULT STDMETHODCALLTYPE subcommands(IExplorerCommand *self, IEnumExplorerCommand **out)
{
    (void)self;
    if (!out) return E_POINTER;
    *out = NULL;
    return E_NOTIMPL;
}
static IExplorerCommandVtbl command_methods = {
    cmd_query, cmd_add, cmd_release, title, icon, tooltip, canonical,
    state, invoke, flags, subcommands
};
static IExplorerCommand command = { &command_methods };

static ULONG STDMETHODCALLTYPE factory_add(IClassFactory *self)
{
    (void)self;
    return InterlockedIncrement(&references);
}
static ULONG STDMETHODCALLTYPE factory_release(IClassFactory *self)
{
    (void)self;
    return InterlockedDecrement(&references);
}
static HRESULT STDMETHODCALLTYPE factory_query(IClassFactory *self, REFIID id, void **out)
{
    if (!out) return E_POINTER;
    *out = NULL;
    if (!IsEqualIID(id, &IID_IUnknown) && !IsEqualIID(id, &IID_IClassFactory))
        return E_NOINTERFACE;
    factory_add(self);
    *out = self;
    return S_OK;
}
static HRESULT STDMETHODCALLTYPE create(IClassFactory *self, IUnknown *outer, REFIID id, void **out)
{
    (void)self;
    if (!out) return E_POINTER;
    *out = NULL;
    if (outer) return CLASS_E_NOAGGREGATION;
    return cmd_query(&command, id, out);
}
static HRESULT STDMETHODCALLTYPE lock_server(IClassFactory *self, BOOL lock)
{
    if (lock) factory_add(self);
    else factory_release(self);
    return S_OK;
}
static IClassFactoryVtbl factory_methods = {
    factory_query, factory_add, factory_release, create, lock_server
};
static IClassFactory factory = { &factory_methods };

/* combaseapi.h declares both entry points without their export attributes. */
#ifdef __clang__
#pragma clang diagnostic ignored "-Wdll-attribute-on-redeclaration"
#endif
__declspec(dllexport) HRESULT WINAPI DllGetClassObject(REFCLSID clsid, REFIID id, void **out)
{
    if (!out) return E_POINTER;
    *out = NULL;
    if (!IsEqualCLSID(clsid, &clsid_sled)) return CLASS_E_CLASSNOTAVAILABLE;
    return factory_query(&factory, id, out);
}
__declspec(dllexport) HRESULT WINAPI DllCanUnloadNow(void)
{
    return InterlockedCompareExchange(&references, 0, 0) == 0 ? S_OK : S_FALSE;
}
