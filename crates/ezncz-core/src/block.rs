use crate::{binary::Bytes, Error, Limits, Result};
use serde::Serialize;

#[derive(Debug, Clone, Copy, Serialize)]
pub struct Block {
    pub kind: u8,
    pub offset: usize,
    /// On-disk payload length, without the five-byte TLV prefix.
    pub declared_len: u32,
    /// Observed record size including the prefix and any smart object extension.
    pub size: usize,
}

impl Block {
    pub fn bytes<'a>(&self, input: &'a [u8]) -> Option<&'a [u8]> {
        input.get(self.offset..)?.get(..self.size)
    }

    pub(crate) fn view<'a>(&self, input: &'a [u8]) -> Bytes<'a> {
        Bytes {
            offset: self.offset,
            data: self.bytes(input).expect("validated block range"),
        }
    }
}

/// Read the outer chain. Never search arbitrary bytes for a new geometry header.
pub fn scan_blocks(data: &[u8], limits: Limits) -> Result<Vec<Block>> {
    if data.len() > limits.max_bytes {
        return Err(Error::limit(0, "file size"));
    }
    let mut blocks = Vec::new();
    let mut offset = 0;
    while offset < data.len() {
        if blocks.len() >= limits.max_blocks {
            return Err(Error::limit(offset, "block count"));
        }
        let b = Bytes {
            data: &data[offset..],
            offset,
        };
        if b.len() < 5 {
            return Err(b.invalid(0, "truncated block header"));
        }
        let kind = b.data[0];
        let declared_len = b.u32(1)?;
        let mut size = (declared_len as usize)
            .checked_add(5)
            .filter(|&n| n <= b.len())
            .ok_or_else(|| b.invalid(1, "block extends past end of input"))?;

        // In 8.5 the declared length of some type 15 records excludes the
        // common 81-byte object prefix. The nested property size is independent.
        if matches!(kind, 21 | 22) && size >= 86 && b.data[5..7] == [15, 15] {
            let base = if kind == 22 { 138 } else { 110 };
            // A plausible next TLV alone is not evidence for the extra 81 bytes.
            // The nested -2 tag and size identify this framing independently
            // of field contents. A regular TLV with type 15 stays untouched.
            let extended = size
                .checked_add(81)
                .ok_or_else(|| b.invalid(1, "size overflow"))?;
            if b.len() >= base + 8
                && extended >= base + 25
                && b.i32(base)? == -2
                && b.u32(base + 4)? as usize == extended - base
            {
                if b.len() < extended {
                    return Err(b.invalid(size, "truncated smart object extension"));
                }
                size = extended;
            }
        }
        blocks.push(Block {
            kind,
            offset,
            declared_len,
            size,
        });
        offset += size;
    }
    Ok(blocks)
}
