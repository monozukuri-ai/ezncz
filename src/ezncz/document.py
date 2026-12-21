"""Snapshot indexes, layer selection and on-demand Python object views."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import astuple
from os import PathLike, fsdecode
from pathlib import Path
from typing import TYPE_CHECKING, TypeVar, overload

from . import _core
from .model import (
    Block,
    Bounds,
    Definition,
    Diagnostic,
    Entity,
    Header,
    Layer,
    Metadata,
    ParseLimits,
    Record,
    _entity,
)

if TYPE_CHECKING:
    from .dxf import DxfReport

Pathish = str | PathLike[str]
Layers = int | str | Iterable[int | str]
T = TypeVar("T")


class _View(Sequence[T]):
    """Keep slices and query results lazy, even for large vertex arrays."""

    def __init__(self, indices: Sequence[int], get: Callable[[int], T]):
        self._indices = indices
        self._get = get

    def __len__(self) -> int:
        return len(self._indices)

    @overload
    def __getitem__(self, index: int) -> T: ...
    @overload
    def __getitem__(self, index: slice) -> _View[T]: ...

    def __getitem__(self, index: int | slice) -> T | _View[T]:
        if isinstance(index, slice):
            return _View(self._indices[index], self._get)
        return self._get(self._indices[index])


class Catalog:
    """Block and record index with no decoded vertex arrays."""

    def __init__(self, native: _core.NativeCatalog):
        self._native = native
        info = native.info()
        header = info["header"]
        for key in ("bounds", "viewport"):
            if header[key] is not None:
                header[key] = Bounds(**header[key])
        self.header = Header(**header)
        self.version = self.header.version
        self.file_size: int = info["file_size"]
        self.counts: dict = info["counts"]
        self.layers = tuple(Layer(**x) for x in info["layers"])
        self.definitions = tuple(Definition(**x) for x in info["definitions"])
        self.metadata = Metadata._from_native(info["metadata"])
        self.projection = self.metadata.projection
        self.diagnostics = tuple(Diagnostic(**x) for x in info["diagnostics"])
        self._preview_index = info["preview_index"]
        self.blocks = _View(
            range(info["block_count"]), lambda i: Block(**native.block(i))
        )
        self.records = _View(
            range(info["record_count"]), lambda i: Record(**native.record(i))
        )

    def block_bytes(self, index: int) -> bytes:
        """Complete block, including the five-byte prefix."""
        return self._native.block_bytes(index)

    def record_bytes(self, index: int) -> bytes:
        """Complete kind-21/22 record, with any smart object extension."""
        return self._native.record_bytes(index)

    @property
    def preview(self) -> bytes | None:
        """Original embedded PNG/BMP preview, when present."""
        if self._preview_index is None:
            return None
        payload = self.block_bytes(self._preview_index)[5:]
        return payload if payload.startswith((b"BM", b"\x89PNG\r\n\x1a\n")) else None

    def _layer_ids(self, layers: Layers | None) -> list[int] | None:
        if layers is None:
            return None
        selected = set()
        for layer in [layers] if isinstance(layers, (str, int)) else layers:
            if isinstance(layer, int) and (
                0 <= layer < len(self.layers) or layer in self.counts["by_layer"]
            ):
                selected.add(layer)
                continue
            ids = [entry.id for entry in self.layers if entry.name == layer]
            if not ids:
                raise KeyError(f"unknown NCZ layer {layer!r}")
            selected.update(ids)
        return sorted(selected)

    def decode_record(self, index: int) -> Entity:
        """Decode one record, including records in a block definition."""
        return _entity(self._native.decode_record(index), self.layers)

    def decode(
        self,
        *,
        layers: Layers | None = None,
        definition: int | str | None = None,
        strict: bool = False,
    ) -> Document:
        """Decode model space or one definition. Names are exact and case-sensitive."""
        if isinstance(definition, str):
            matches = [
                i for i, d in enumerate(self.definitions) if d.name == definition
            ]
            if len(matches) != 1:
                raise KeyError(f"unknown or ambiguous NCZ definition {definition!r}")
            definition = matches[0]
        native = self._native.decode(self._layer_ids(layers), definition, strict)
        return Document(self, native)


class Document:
    """A decoded selection with lazy access to typed entities and the source bytes."""

    def __init__(self, catalog: Catalog, native: _core.NativeDocument):
        self._native = native
        self.catalog = catalog
        self.header = catalog.header
        self.version = catalog.version
        self.layers = catalog.layers
        self.metadata = catalog.metadata
        self.projection = catalog.projection
        self.definitions = catalog.definitions
        self.diagnostics = tuple(Diagnostic(**x) for x in native.diagnostics())
        self.entities = _View(
            range(len(native)), lambda i: _entity(native.entity(i), catalog.layers)
        )

    def __len__(self) -> int:
        return len(self.entities)

    def __iter__(self) -> Iterator[Entity]:
        return iter(self.entities)

    def query(
        self, types: str = "*", *, layers: Layers | None = None
    ) -> Sequence[Entity]:
        """Return matching entities in source order, e.g. query("LINE TEXT")."""
        if layers is None and types == "*":
            return self.entities
        ids = self._native.indices(
            types.upper().split(), self.catalog._layer_ids(layers)
        )
        return _View(ids, self.entities.__getitem__)

    @property
    def bounds(self) -> Bounds | None:
        value = self._native.bounds()
        return Bounds(*value) if value is not None else None

    @property
    def counts(self) -> dict[str, int]:
        return self._native.counts()

    @property
    def tables(self) -> dict[str, Sequence[Entity]]:
        """Graphical @TAB groups, including cells without insertion coordinates."""
        return {
            key: _View(indices, self.entities.__getitem__)
            for key, indices in self._native.table_indices().items()
        }

    def raw(self, entity: Entity) -> bytes:
        """Source record including opaque bytes. Use with entities from this catalog."""
        return self.catalog.record_bytes(entity.record_index)

    def to_dxf(
        self, path: Pathish, *, flat: bool = False, xdata: bool = True
    ) -> DxfReport:
        """Write a DXF file and return its conversion report."""
        from .dxf import write_dxf

        return write_dxf(self, path, flat=flat, xdata=xdata)

    def to_svg(self, path: Pathish | None = None, **options) -> str:
        """Render an SVG preview, optionally saving it."""
        from .render import svg

        output = svg(self, **options)
        if path is not None:
            Path(path).write_text(output, encoding="utf-8")
        return output

    def to_html(self, path: Pathish, **options) -> None:
        """Write a standalone, interactive preview with layer controls."""
        from .render import html

        Path(path).write_text(html(self, **options), encoding="utf-8")

    def to_pdf(self, path: Pathish, **options) -> None:
        """Write a single-page PDF of the preview."""
        try:
            import cairosvg
        except ImportError as e:
            raise ImportError("PDF export requires ezncz[pdf] and Cairo") from e
        cairosvg.svg2pdf(bytestring=self.to_svg(**options).encode(), write_to=str(path))

    def to_geojson(self, path: Pathish | None = None, *, source_crs, **options) -> dict:
        """Project into WGS 84 longitude/latitude from a caller-supplied CRS."""
        from .gis import geojson

        return geojson(self, path, source_crs=source_crs, **options)

    def to_geopackage(
        self, path: Pathish, *, source_crs, segments: int = 96, overwrite: bool = False
    ) -> dict[str, int]:
        """Keep source XY in a GeoPackage. Return the row count of each table."""
        from .gpkg import write_geopackage

        return write_geopackage(
            self, path, source_crs=source_crs, segments=segments, overwrite=overwrite
        )

    def _repr_svg_(self) -> str:
        return self.to_svg(width=960, height=640)


def scan(source: bytes | Pathish, *, limits: ParseLimits | None = None) -> Catalog:
    """Index a file path or a bytes snapshot without materializing geometry."""
    budgets = astuple(limits or ParseLimits())
    if any(n < 0 for n in budgets):
        raise ValueError("parse limits must be nonnegative")
    if isinstance(source, bytes):
        return Catalog(_core.scan_bytes(source, budgets))
    return Catalog(_core.scan_file(fsdecode(source), budgets))


def read(
    source: bytes | Pathish,
    *,
    layers: Layers | None = None,
    strict: bool = False,
    limits: ParseLimits | None = None,
) -> Document:
    """Read an NCZ snapshot or file. Pass strict=True to reject unknown geometry."""
    return scan(source, limits=limits).decode(layers=layers, strict=strict)


def readfile(
    path: Pathish,
    *,
    layers: Layers | None = None,
    strict: bool = False,
    limits: ParseLimits | None = None,
) -> Document:
    """Read model space from an NCZ file."""
    return read(fsdecode(path), layers=layers, strict=strict, limits=limits)
