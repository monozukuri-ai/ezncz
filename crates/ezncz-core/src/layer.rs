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
            visible: None,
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

/// Bit 0 of the flags is the display state in drawings of 8.x producers:
/// their embedded previews leave out the layers that have it clear. The
/// corpus has no older drawing that shows what the bit means there (a 5.1
/// file has it clear in every layer that carries geometry), so older and
/// unnamed producers stay undecided.
pub(crate) fn apply_visibility(layers: &mut [Layer], version: Option<&str>) {
    if !version.is_some_and(stores_display_state) {
        return;
    }
    for layer in layers {
        layer.visible = Some(layer.flags & 1 != 0);
    }
}

fn stores_display_state(version: &str) -> bool {
    let major = version.split('.').next().unwrap_or_default();
    major.bytes().all(|b| b.is_ascii_digit()) && major.parse::<u32>().is_ok_and(|v| v >= 8)
}

#[cfg(test)]
mod tests {
    use super::stores_display_state;

    #[test]
    fn display_state_starts_with_major_8() {
        for version in ["8.0.1.1687", "8.5.0.1654", "8", "9.0.0.1", "10.2"] {
            assert!(stores_display_state(version), "{version}");
        }
        for version in [
            "7.6.0.511",
            "5.2.0.1000-SAMPLE",
            "5.1.0.938N",
            "",
            "x.8",
            "8a.5",
            "-8.5",
        ] {
            assert!(!stores_display_state(version), "{version}");
        }
    }
}
