use crate::{Bounds, Error, Point3, Result};
use encoding_rs::WINDOWS_1254;

/// A field reader restricted to one record, with absolute error positions.
#[derive(Clone, Copy)]
pub(crate) struct Bytes<'a> {
    pub data: &'a [u8],
    pub offset: usize,
}

impl<'a> Bytes<'a> {
    pub fn len(self) -> usize {
        self.data.len()
    }

    pub fn invalid(self, at: usize, why: &str) -> Error {
        Error::invalid(self.offset.saturating_add(at), why)
    }

    pub fn slice(self, at: usize, n: usize) -> Result<&'a [u8]> {
        self.data
            .get(at..)
            .and_then(|rest| rest.get(..n))
            .ok_or_else(|| self.invalid(at, "field extends past the end of the record"))
    }

    pub fn array<const N: usize>(self, at: usize) -> Result<[u8; N]> {
        Ok(self
            .slice(at, N)?
            .try_into()
            .expect("slice has exactly N bytes"))
    }

    pub fn u8(self, at: usize) -> Result<u8> {
        Ok(self.array::<1>(at)?[0])
    }
    pub fn u16(self, at: usize) -> Result<u16> {
        Ok(u16::from_le_bytes(self.array(at)?))
    }
    pub fn i16(self, at: usize) -> Result<i16> {
        Ok(i16::from_le_bytes(self.array(at)?))
    }
    pub fn u32(self, at: usize) -> Result<u32> {
        Ok(u32::from_le_bytes(self.array(at)?))
    }
    pub fn i32(self, at: usize) -> Result<i32> {
        Ok(i32::from_le_bytes(self.array(at)?))
    }

    pub fn f32(self, at: usize) -> Result<f64> {
        self.finite(at, f32::from_le_bytes(self.array(at)?) as f64)
    }

    pub fn f64(self, at: usize) -> Result<f64> {
        self.finite(at, f64::from_le_bytes(self.array(at)?))
    }

    fn finite(self, at: usize, v: f64) -> Result<f64> {
        if v.is_finite() {
            Ok(v)
        } else {
            Err(self.invalid(at, "non-finite floating-point value"))
        }
    }

    pub fn string(self, at: usize, max: usize) -> Result<String> {
        let n = self.u8(at)? as usize;
        if n > max {
            return Err(self.invalid(at, "string length exceeds its slot"));
        }
        Ok(decode(self.slice(at + 1, n)?))
    }

    pub fn xy(self, at: usize, z: f64) -> Result<Point3> {
        let y = self.f64(at)?;
        let x = self.f64(at + 8)?;
        Point3::checked(x, y, z)
            .ok_or_else(|| self.invalid(at, "coordinate outside supported range"))
    }

    pub fn point(self, at: usize) -> Result<Point3> {
        self.xy(at, self.f32(at + 16)?)
    }

    pub fn bounds(self, at: usize) -> Option<Bounds> {
        let a = self.xy(at, 0.0).ok()?;
        let b = self.xy(at + 16, 0.0).ok()?;
        (a.x <= b.x && a.y <= b.y).then_some(Bounds {
            min_x: a.x,
            min_y: a.y,
            max_x: b.x,
            max_y: b.y,
        })
    }
}

pub(crate) fn decode(data: &[u8]) -> String {
    let bytes = data.split(|&c| c == 0).next().unwrap_or_default();
    WINDOWS_1254
        .decode_without_bom_handling(bytes)
        .0
        .into_owned()
}
