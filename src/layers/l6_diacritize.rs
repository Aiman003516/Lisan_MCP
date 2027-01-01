//! Layer 6: Replaceable offline Arabic diacritizer contract (`L4` review-only advisory).

use std::io::Write;
use std::path::PathBuf;
use std::process::{Command, Stdio};

#[derive(Debug, Clone)]
pub struct DiacritizeRequest {
    pub text: String,
    pub mode: String,
    pub preserve_existing: bool,
}

impl DiacritizeRequest {
    pub fn normalized_mode(&self) -> &'static str {
        match self.mode.as_str() {
            "accurate" => "accurate",
            "ambiguity_only" => "ambiguity_only",
            _ => "fast",
        }
    }
}

/// Pluggable backend trait so Layer 6 can swap ONNX models or move to native Rust later.
pub trait DiacritizeBackend: Send + Sync {
    fn id(&self) -> &'static str;
    fn diacritize(&self, req: &DiacritizeRequest) -> Result<String, String>;
}

/// Default Layer 6 backend delegating to `pipeline/diacritize.py` (`nano` / `catt_ed_int8`).
#[derive(Debug, Default)]
pub struct PythonOnnxDiacritizer;

impl PythonOnnxDiacritizer {
    fn resolve_script() -> PathBuf {
        let cwd_p = PathBuf::from("pipeline").join("diacritize.py");
        if cwd_p.exists() {
            return cwd_p;
        }
        std::env::current_exe()
            .ok()
            .and_then(|exe| {
                exe.parent()
                    .map(|p| p.join("..").join("..").join("pipeline").join("diacritize.py"))
            })
            .unwrap_or(cwd_p)
    }
}

impl DiacritizeBackend for PythonOnnxDiacritizer {
    fn id(&self) -> &'static str {
        "python_onnx_diacritizer"
    }

    fn diacritize(&self, req: &DiacritizeRequest) -> Result<String, String> {
        let script_path = Self::resolve_script();
        if !script_path.exists() {
            return Err(format!(
                "Layer 6 script not found at {}",
                script_path.display()
            ));
        }
        let payload = serde_json::json!({
            "text": req.text,
            "mode": req.normalized_mode(),
            "preserve_existing": req.preserve_existing,
        });
        let py_bin = std::env::var("LISAN_PYTHON").unwrap_or_else(|_| "python".to_string());
        let mut child = Command::new(&py_bin)
            .arg(&script_path)
            .arg("--stdin-json")
            .env("PYTHONUTF8", "1")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .map_err(|e| format!("Failed to launch Layer 6 diacritizer ({py_bin}): {e}"))?;
        if let Some(mut stdin) = child.stdin.take() {
            stdin
                .write_all(payload.to_string().as_bytes())
                .map_err(|e| e.to_string())?;
        }
        let output = child.wait_with_output().map_err(|e| e.to_string())?;
        if !output.status.success() {
            let err_txt = String::from_utf8_lossy(&output.stderr);
            return Err(format!(
                "diacritize_text failed (exit={}): {}",
                output.status,
                err_txt.trim()
            ));
        }
        Ok(String::from_utf8_lossy(&output.stdout).trim().to_string())
    }
}
