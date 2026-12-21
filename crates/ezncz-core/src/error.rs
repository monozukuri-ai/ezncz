use serde::Serialize;
use std::fmt;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
pub enum ErrorKind {
    Io,
    Invalid,
    Limit,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct Error {
    pub kind: ErrorKind,
    pub offset: usize,
    pub message: String,
}

pub type Result<T> = std::result::Result<T, Error>;

impl Error {
    pub(crate) fn invalid(offset: usize, message: impl Into<String>) -> Self {
        Self {
            kind: ErrorKind::Invalid,
            offset,
            message: message.into(),
        }
    }

    pub(crate) fn limit(offset: usize, what: &str) -> Self {
        Self {
            kind: ErrorKind::Limit,
            offset,
            message: format!("{what} limit exceeded"),
        }
    }
}

impl From<std::io::Error> for Error {
    fn from(value: std::io::Error) -> Self {
        Self {
            kind: ErrorKind::Io,
            offset: 0,
            message: value.to_string(),
        }
    }
}

impl fmt::Display for Error {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{} at byte {}", self.message, self.offset)
    }
}

impl std::error::Error for Error {}

/// Non-fatal differences from the supported layouts.
#[derive(Debug, Clone, Serialize)]
pub struct Diagnostic {
    pub offset: usize,
    pub code: &'static str,
    pub message: String,
}

impl Diagnostic {
    pub(crate) fn new(offset: usize, code: &'static str, message: impl Into<String>) -> Self {
        Self {
            offset,
            code,
            message: message.into(),
        }
    }
}
