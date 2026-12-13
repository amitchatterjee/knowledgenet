import bisect
from decimal import Decimal
from typing import Any
from collections.abc import Hashable, Callable

from knowledgenet.core.tracer import trace

class Element:
    def __init__(self, prev: Element | None, next: Element | None, obj: Hashable, ordinal: int, weight: Decimal):
        self.prev = prev
        self.next = next
        self.obj = obj
        self.ordinal = ordinal
        self.weight = weight

    def __str__(self) -> str:
        #return f"Element:({self.obj}, prev:{self.prev.obj if self.prev else None}, next:{self.next.obj if self.next else None} weight:{self.ord})"
        return f"Element:({self.obj}, weight:{self.weight})"

    def __repr__(self) -> str:
        return self.__str__()

class Graph:
    def __init__(self, id: str, comparator: Callable[[Hashable, Hashable], int] | None = None,
                 key_func: Callable[[Hashable], Hashable] | None = None) -> None:
        if comparator is not None and key_func is not None:
            raise ValueError("Graph accepts at most one of comparator, key_func - not both")
        self.first: Element | None = None
        self.last: Element | None = None
        self.cursors: dict[str, Element | None] = {}
        self.id = id
        self.comparator = comparator
        self.key_func = key_func
        # Ordinal-based fast path (comparator and key_func both None): for
        # each distinct ordinal currently present, the last element of its
        # contiguous run (same-ordinal elements always stay contiguous by
        # construction), and the small set of distinct ordinals, kept
        # sorted. Lets add() splice directly instead of scanning the whole
        # list to find where a new ordinal belongs. Unused (and left empty)
        # when comparator or key_func is set.
        self._ordinal_tail: dict[int, Element] = {}
        self._sorted_ordinals: list[int] = []
        # Comparator path only (unused, left empty, otherwise): all current
        # elements, kept in the same order as the linked list (i.e. sorted
        # by comparator), so _add_scan/delete_element can locate a position
        # via binary search instead of a full O(graph size) scan.
        self._sorted_by_comparator: list[Element] = []
        # key_func path only (unused, left empty, otherwise): the same
        # ordinal-style index as above, keyed by key_func(obj) instead of
        # the caller-supplied int ordinal - a generalization of the ordinal
        # fast path to arbitrary comparable keys, so a key-decomposable
        # ordering gets the same O(log n)-lookup/O(1)-splice treatment with
        # zero comparator calls at all (not even the O(log n) of the
        # comparator path above).
        # Any, not Hashable: bisect needs the key type to support `<`, which
        # Hashable alone doesn't guarantee statically - enforced at runtime
        # by whatever key_func actually returns, same as the ordinal path
        # relies on int's `<` without a static guarantee of its own either.
        self._key_tail: dict[Any, Element] = {}
        self._sorted_keys: list[Any] = []

    def __str__(self) -> str:
        return f"Graph({self.id})"

    def __repr__(self) -> str:
        return self.__str__()

    def _weight(self, prev: Element | None, next: Element | None) -> Decimal:
        p_weight = prev.weight if prev else Decimal(0)
        n_weight = next.weight if next else p_weight + Decimal(100)
        return (p_weight + n_weight) / Decimal(2)

    def add(self, obj: Hashable, ordinal: int = 0) -> Element:
        if self.comparator:
            added_element = self._add_scan(obj, ordinal)
        elif self.key_func:
            added_element = self._add_by_key(obj, ordinal)
        else:
            added_element = self._add_by_ordinal(obj, ordinal)

        if added_element.next is None:
            self.last = added_element

        # adjust cursors
        for name, cursor in self.cursors.items():
            if added_element.next == cursor:
                # If the element being added is just before the cursor, adjust it
                self.cursors[name] = added_element

        return added_element

    def _add_scan(self, obj: Hashable, ordinal: int) -> Element:
        # Comparator-based ordering: an arbitrary total order over obj, not
        # indexable by ordinal the way the default path is. Locates the
        # insertion point via binary search over _sorted_by_comparator
        # (O(log n) comparator calls) instead of the O(graph size) scan this
        # used to do, then splices into the linked list in O(1).
        if not self.first:
            first_element = Element(None, None, obj, ordinal, self._weight(None, None))
            self.first = first_element
            self._sorted_by_comparator.append(first_element)
            return first_element

        idx = self._bisect_right_by_comparator(obj)
        if idx < len(self._sorted_by_comparator):
            added_element = self._insert(obj, ordinal, self._sorted_by_comparator[idx])
        else:
            last = self._sorted_by_comparator[-1]
            added_element = Element(last, None, obj, ordinal, self._weight(last, None))
            last.next = added_element
        self._sorted_by_comparator.insert(idx, added_element)
        return added_element

    def _bisect_right_by_comparator(self, obj: Hashable) -> int:
        # Hand-rolled rather than bisect.bisect_right(..., key=...): that
        # key function would need to apply uniformly to both obj (raw) and
        # this list's entries (Elements wrapping obj), which aren't the same
        # shape - plain binary search avoids that mismatch. Mirrors
        # bisect_right's tie-breaking: equal-comparing elements are placed
        # after all existing equal ones, preserving insertion order among
        # ties, matching the scan this replaces.
        comparator = self.comparator
        assert comparator is not None
        lo, hi = 0, len(self._sorted_by_comparator)
        while lo < hi:
            mid = (lo + hi) // 2
            if comparator(obj, self._sorted_by_comparator[mid].obj) < 0:
                hi = mid
            else:
                lo = mid + 1
        return lo

    def _add_by_ordinal(self, obj: Hashable, ordinal: int) -> Element:
        tail = self._ordinal_tail.get(ordinal)
        if tail is not None:
            added_element = self._insert_after(obj, ordinal, tail)
        else:
            idx = bisect.bisect_left(self._sorted_ordinals, ordinal)
            prev = self._ordinal_tail[self._sorted_ordinals[idx - 1]] if idx > 0 else None
            if prev is not None:
                added_element = self._insert_after(obj, ordinal, prev)
            else:
                next_el = self.first
                added_element = Element(None, next_el, obj, ordinal, self._weight(None, next_el))
                if next_el:
                    next_el.prev = added_element
                self.first = added_element
            self._sorted_ordinals.insert(idx, ordinal)
        self._ordinal_tail[ordinal] = added_element
        return added_element

    def _add_by_key(self, obj: Hashable, ordinal: int) -> Element:
        # Same shape as _add_by_ordinal, generalized from the caller-supplied
        # int ordinal to key_func(obj) - an arbitrary comparable key computed
        # once per node, not per comparison. Zero calls to anything on
        # repeat lookups (the dict hit below), and exactly one key_func call
        # on a new key - no comparator calls at all, unlike _add_scan.
        key_func = self.key_func
        assert key_func is not None
        key = key_func(obj)
        tail = self._key_tail.get(key)
        if tail is not None:
            added_element = self._insert_after(obj, ordinal, tail)
        else:
            idx = bisect.bisect_left(self._sorted_keys, key)
            prev = self._key_tail[self._sorted_keys[idx - 1]] if idx > 0 else None
            if prev is not None:
                added_element = self._insert_after(obj, ordinal, prev)
            else:
                next_el = self.first
                added_element = Element(None, next_el, obj, ordinal, self._weight(None, next_el))
                if next_el:
                    next_el.prev = added_element
                self.first = added_element
            self._sorted_keys.insert(idx, key)
        self._key_tail[key] = added_element
        return added_element

    def _insert_after(self, obj: Hashable, ordinal: int, prev: Element) -> Element:
        next_el = prev.next
        element = Element(prev, next_el, obj, ordinal, self._weight(prev, next_el))
        prev.next = element
        if next_el:
            next_el.prev = element
        return element

    def _insert(self, obj: Hashable, ordinal: int, current: Element) -> Element:
        '''
        Insert object to the left of the current element
        '''
        prev = current.prev
        element = Element(prev, current, obj, ordinal, self._weight(prev,current))
        if prev:
            prev.next = element
        else:
            self.first = element

        current.prev = element
        return element

    def delete(self, obj: Hashable) -> tuple[bool, Element | None]:
        element = self.first
        while element:
            if obj == element.obj:
                next = self.delete_element(element)
                return True, next
            element = element.next
        # Element is not found
        return False, None

    def delete_element(self, element: Element) -> Element | None:
        prev: Element | None = element.prev
        next: Element | None = element.next
        if prev:
            if next:
                # Removing an element between two elements
                prev.next = next
                next.prev = prev
            else:
                # Removing an element that is at the end of the list
                prev.next = None
        else:
            if next:
                # Removing an element that at the beginning of the list
                next.prev = None
                self.first = next
            else:
                # Removing the only element from the list
                self.first = None

        if self.last is element:
            self.last = prev

        if self.comparator is not None:
            self._remove_from_comparator_index(element)
        elif self.key_func is not None:
            self._remove_from_key_index(element, prev)
        else:
            if self._ordinal_tail.get(element.ordinal) is element:
                # This element was the tail of its ordinal's contiguous run -
                # the index needs to follow the run's new tail, or be dropped
                # entirely if this was the run's only element.
                ordinal = element.ordinal
                if prev is not None and prev.ordinal == ordinal:
                    self._ordinal_tail[ordinal] = prev
                else:
                    del self._ordinal_tail[ordinal]
                    idx = bisect.bisect_left(self._sorted_ordinals, ordinal)
                    if idx < len(self._sorted_ordinals) and self._sorted_ordinals[idx] == ordinal:
                        self._sorted_ordinals.pop(idx)

        for name,cursor in self.cursors.items():
            if element == cursor:
                # If this element is currently being iterated on, move the pointer forward
                self.cursors[name] = next

        return next

    def _remove_from_comparator_index(self, element: Element) -> None:
        # bisect_right's tie-breaking means every element comparing equal to
        # element.obj - this element included - sits in the run just before
        # the returned index; scan that run backwards for this exact
        # Element by identity, since bisect only locates a position, and
        # several elements can tie under the comparator.
        idx = self._bisect_right_by_comparator(element.obj)
        i = idx - 1
        while i >= 0 and self._sorted_by_comparator[i] is not element:
            i -= 1
        if i >= 0:
            self._sorted_by_comparator.pop(i)

    def _remove_from_key_index(self, element: Element, prev: Element | None) -> None:
        # Same cleanup as the ordinal path's _ordinal_tail/_sorted_ordinals
        # block above, generalized from element.ordinal to key_func(element.obj).
        key_func = self.key_func
        assert key_func is not None
        key = key_func(element.obj)
        if self._key_tail.get(key) is element:
            if prev is not None and key_func(prev.obj) == key:
                self._key_tail[key] = prev
            else:
                del self._key_tail[key]
                idx = bisect.bisect_left(self._sorted_keys, key)
                if idx < len(self._sorted_keys) and self._sorted_keys[idx] == key:
                    self._sorted_keys.pop(idx)

    def new_cursor(self, cursor_name: str = 'default', element: Element | None = None) -> None:
        if not element:
            self.cursors[cursor_name] = self.first
        else:
            self.cursors[cursor_name] = element

    def get_cursor(self, cursor_name: str = 'default') -> Element | None:
        return self.cursors[cursor_name]

    def next(self, cursor_name: str = 'default') -> Hashable:
        return (cursor := self.next_element(cursor_name)) and cursor.obj

    # @trace(level=13, filter=lambda args,kwargs: len(args) < 2 or args[1] == 'default')
    # - commented out: main RETE traversal loop (session.py's `while element
    # := self.graph.next_element()`), 2.78M calls at 300 claims - now the
    # dominant remaining @trace() cost after node.py/container.py were
    # de-instrumented. Uncomment to restore.
    def next_element(self, cursor_name: str = 'default') -> Element | None:
        cursor = self.cursors[cursor_name]
        if not cursor:
            return None
        self.cursors[cursor_name] = cursor.next
        return cursor

    @trace(level=13, filter=lambda args,kwargs: len(args) < 2 or args[1] == 'default')
    def next_elements(self, cursor_name: str = 'default') -> list[Element]:
        cursors = []
        ordinal = None
        while cursor := self.cursors[cursor_name]:
            if ordinal is not None and cursor.ordinal != ordinal:
                break
            cursors.append(cursor)
            ordinal = cursor.ordinal
            self.cursors[cursor_name] = cursor.next
        return cursors

    def compare(self, element1: Element, element2: Element) -> Decimal:
        return element1.weight - element2.weight

    def cursor_is_left_of(self, element: Element, cursor_name: str = 'default') -> bool:
        cursor = self.cursors[cursor_name]
        return self.compare(cursor, element) < 0 if cursor else False

    def cursor_is_right_of(self, element: Element, cursor_name: str = 'default') -> bool:
        cursor = self.cursors[cursor_name]
        return self.compare(cursor, element) > 0 if cursor else False

    def cursor_is_on(self, element: Element, cursor_name: str = 'default') -> bool:
        cursor = self.cursors[cursor_name]
        return self.compare(cursor, element) == 0 if cursor else False

    def to_list(self, cursor_name: str = 'default', element: Element | None = None) -> list[Hashable]:
        result = []
        self.new_cursor(cursor_name, element)
        while True:
            obj = self.next(cursor_name)
            if obj is None:
                break
            result.append(obj)
        return result

    def to_element_list(self, cursor_name: str = 'default', element: Element | None = None) -> list[Element]:
        result = []
        self.new_cursor(cursor_name, element)
        while element:= self.next_element(cursor_name):
            result.append(element)
        return result
