use crate::{binary::Bytes, Diagnostic, Layer, Result};

pub(crate) fn parse_layers(b: Bytes<'_>, notes: &mut Vec<Diagnostic>) -> Result<Vec<Layer>> {
    let count = b.u16(16)? as usize;
    let alt = b.u16(5)? as usize;
    // The synthetic 5.2 sample has the count at +5, with only the name
    // present in the last entry. Require the exact shape, even for recovery.
    let short = alt > 0 && b.len() == 14 + 29 * alt && b.len() != 18 + 29 * count;
    let n = if short {
        notes.push(Diagnostic::new(
            b.offset,
            "short_layer_table",
            "alternate count and partial final layer style",
        ));
        alt
    } else {
        b.slice(18, 29 * count)?;
        count
    };
    let mut layers = Vec::with_capacity(n);
    for i in 0..n {
        let at = 18 + i * 29;
        let name = b.string(at + 4, 20)?;
        layers.push(Layer {
            id: i as u16,
            name,
            flags: b.u32(at)?,
            color_index: b.u16(at + 25).ok(),
            line_style: b.u16(at + 27).ok(),
            rgb: None,
        });
    }
    Ok(layers)
}

pub(crate) fn apply_colors(b: Bytes<'_>, layers: &mut [Layer]) -> Result<()> {
    let count = b.u32(20)? as usize;
    if count > (b.len() - 24) / 256 {
        return Err(b.invalid(20, "truncated LEX.ST2 table"));
    }
    for (i, layer) in layers.iter_mut().take(count).enumerate() {
        layer.rgb = Some(b.array(79 + i * 256)?);
    }
    Ok(())
}
