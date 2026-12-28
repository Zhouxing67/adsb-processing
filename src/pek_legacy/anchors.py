"""Read-only stand coordinates and their spatial index for one PEK run."""

from collections.abc import Callable, Iterator, Mapping

from scipy.spatial import KDTree


class IndexedAnchors[T](Mapping[str, T]):
    def __init__(
        self, anchors: Mapping[str, T], xy: Callable[[T], tuple[float, float]]
    ) -> None:
        self._points = dict(anchors)
        self.names = tuple(self._points)
        self.tree = KDTree([xy(p) for p in self._points.values()]) if self.names else None

    def __getitem__(self, name: str) -> T:
        return self._points[name]

    def __iter__(self) -> Iterator[str]:
        return iter(self.names)

    def __len__(self) -> int:
        return len(self.names)
