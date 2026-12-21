use crate::{
    binary::{decode, Bytes},
    metadata, Error, Geometry, Result, SmartField,
};

fn utf8(b: Bytes<'_>, cursor: &mut usize) -> Result<String> {
    // The length is a 7-bit encoded byte count, including for Turkish text.
    let mut count = 0u32;
    for shift in (0..=28).step_by(7) {
        let byte = b.u8(*cursor)?;
        *cursor += 1;
        if shift == 28 && byte > 15 {
            break;
        }
        count |= ((byte & 127) as u32) << shift;
        if byte < 128 {
            let s = std::str::from_utf8(b.slice(*cursor, count as usize)?)
                .map_err(|_| b.invalid(*cursor, "invalid UTF-8 smart attribute"))?;
            *cursor += s.len();
            return Ok(s.to_owned());
        }
    }
    Err(b.invalid(*cursor, "invalid variable-length string size"))
}

fn field_count(b: Bytes<'_>, at: usize, min_size: usize) -> Result<usize> {
    let count = b.u32(at)? as usize;
    if count > (b.len() - at - 4) / min_size {
        return Err(b.invalid(at, "invalid smart property count"));
    }
    if count > 16_384 {
        return Err(Error::limit(b.offset + at, "smart property count"));
    }
    Ok(count)
}

fn typed_fields(b: Bytes<'_>, at: usize) -> Result<Vec<SmartField>> {
    let count = field_count(b, at, 11)?;
    let mut cursor = at + 4;
    let mut fields = Vec::with_capacity(count);
    for _ in 0..count {
        let name = utf8(b, &mut cursor)?;
        let type_code = Some(b.u8(cursor)?);
        cursor += 1;
        let value = utf8(b, &mut cursor)?;
        let display_name = Some(utf8(b, &mut cursor)?);
        let flags = Some(b.array(cursor)?);
        cursor += 7;
        fields.push(SmartField {
            name,
            type_code,
            value,
            display_name,
            flags,
        });
    }
    if !matches!(b.len() - cursor, 0 | 4) {
        return Err(b.invalid(cursor, "unrecognized smart property tail"));
    }
    Ok(fields)
}

fn properties(
    b: Bytes<'_>,
    at: usize,
    remaining: &mut usize,
) -> Result<(Option<String>, Vec<SmartField>)> {
    let count = field_count(b, at, 15)?;
    let mut cursor = at + 4;
    let mut fields = Vec::with_capacity(count);
    let mut owner = None;
    for _ in 0..count {
        let name = b.string(cursor, 10)?;
        let n = b.u32(cursor + 11)? as usize;
        cursor += 15;
        let raw = b.slice(cursor, n)?;
        let value = if name == "XML" {
            *remaining = remaining
                .checked_sub(n)
                .ok_or_else(|| Error::limit(b.offset + cursor, "smart XML size"))?;
            let value = metadata::xml_text("XML", raw);
            if let Ok(doc) = metadata::xml(&value) {
                owner = doc.root_element().attribute("NCOwner").map(str::to_owned);
            }
            value
        } else {
            decode(raw)
        };
        cursor += n;
        fields.push(SmartField {
            name,
            value,
            type_code: None,
            display_name: None,
            flags: None,
        });
    }
    if cursor != b.len() {
        return Err(b.invalid(cursor, "unexpected smart property tail"));
    }
    Ok((owner, fields))
}

pub(super) fn object(b: Bytes<'_>, p: usize, remaining: &mut usize) -> Result<Geometry> {
    let position = b.point(8)?;
    let scale = b.f32(p)?;
    let rotation = b.f32(p + 4)?;
    let at = p + 49;
    let (owner, fields) = if b.data.get(at..at + 4) == Some(&[0xff, 0xff, 0x0f, 0x10]) {
        (None, typed_fields(b, at + 4)?)
    } else if b.data.get(at..at + 6) == Some(b"\x05~~P~~") {
        properties(b, at + 11, remaining)?
    } else {
        return Err(b.invalid(at, "unsupported smart object payload"));
    };
    Ok(Geometry::SmartObject {
        position,
        rotation,
        scale,
        owner,
        fields,
    })
}
