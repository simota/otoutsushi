use objc2::{
    encode::Encode,
    runtime::{AnyClass, AnyObject, Imp, Sel},
    sel, MainThreadMarker,
};
use objc2_app_kit::{NSApplication, NSApplicationTerminateReply};
use std::{ffi::CString, sync::OnceLock};
use tauri::Manager;

static APP: OnceLock<tauri::AppHandle> = OnceLock::new();

extern "C-unwind" fn should_terminate(
    _: &AnyObject,
    _: Sel,
    _: &NSApplication,
) -> NSApplicationTerminateReply {
    if let Some(window) = APP.get().and_then(|app| app.get_webview_window("main")) {
        // Quit from the menu, shortcut, or Dock must use the same unsaved-edit
        // confirmation as closing the window. Tauri exits after its destruction.
        let _ = window.close();
        NSApplicationTerminateReply::TerminateCancel
    } else {
        NSApplicationTerminateReply::TerminateNow
    }
}

pub fn install_quit_guard(app: &tauri::AppHandle) -> Result<(), Box<dyn std::error::Error>> {
    let main_thread = MainThreadMarker::new().ok_or("Quit guard requires the main thread")?;
    let delegate = NSApplication::sharedApplication(main_thread)
        .delegate()
        .ok_or("Missing application delegate")?;
    let object: &AnyObject = (*delegate).as_ref();
    let class = object.class();
    let selector = sel!(applicationShouldTerminate:);
    // Tao currently omits this delegate method. Refuse to overwrite a future
    // implementation so a runtime upgrade cannot silently change exit behavior.
    if class.responds_to(selector) {
        return Err(
            "Application delegate already handles termination; review the quit guard".into(),
        );
    }
    APP.set(app.clone())
        .map_err(|_| "Quit guard is already installed")?;
    let method = should_terminate
        as extern "C-unwind" fn(&AnyObject, Sel, &NSApplication) -> NSApplicationTerminateReply;
    let encoding = CString::new(format!("{}@:@", NSApplicationTerminateReply::ENCODING))?;
    // SAFETY: Installed once on the main thread, on the existing delegate class.
    // The callback's ABI and encoding match applicationShouldTerminate: exactly;
    // no instance layout, existing method, or delegate ownership is changed.
    let installed = unsafe {
        let implementation: Imp = std::mem::transmute(method);
        objc2::ffi::class_addMethod(
            (class as *const AnyClass).cast_mut(),
            selector,
            implementation,
            encoding.as_ptr(),
        )
    };
    if !installed.as_bool() {
        return Err("Unable to install the application quit guard".into());
    }
    Ok(())
}
