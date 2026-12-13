import uuid
from knowledgenet.core.graph import Graph

def test_insert():
    g = Graph(str(uuid.uuid4()))
    # Add first element to an empty
    g.add(1,1)
    # Append at the end of the list
    g.add(10,10)
    # Insert between two elements
    g.add(5,5)
    # Insert at beginning
    g.add(0,0)
    result = g.to_list()
    assert len(result) == 4
    assert result == [0,1,5,10]
    
def test_delete():
    g = Graph(str(uuid.uuid4()))
    for i in range(0,10):
        g.add(i,i)

    # Delete the first element
    g.delete(0)
    # Delete the last element
    g.delete(9)
    # Delete an element in the middle
    g.delete(5)
    result = g.to_list()
    assert len(result) == 7
    assert result == [1,2,3,4,6,7,8]

    # Delete the remaining
    for each in result:
        g.delete(each)
    result = g.to_list()
    assert len(result) == 0

def test_delete_with_next():
    g = Graph(str(uuid.uuid4()))
    for i in range(0,10):
        g.add(i,i)
    result = []
    g.new_cursor()
    for i in range(0,5):
        obj = g.next()
        if obj is None:
            break
        result.append(obj)
    assert len(result) == 5
    assert result == [0,1,2,3,4]
    # The iterator is now pointing to 5
    g.delete(5)
    # Verify that the iterator has moved to the next element
    obj = g.next()
    assert obj is not None
    assert obj == 6

    # Delete the remaining elements to the right
    for i in range(6,10):
        g.delete(i)
    # The iterator should be null as we deleted the 5 elements to the right
    assert g.next() is None

    # Verify size and content
    assert g.to_list() == [0,1,2,3,4]

def test_return_and_start():
    g = Graph(str(uuid.uuid4()))
    saved_node = None
    for i in range(0,10):
        # Reverse the insertion order, but it should still get ordered correctly
        node = g.add(9-i, 9-i)
        if i == 5:
            # Save the middle node
            saved_node = node
    result = g.to_list(element=saved_node)
    # Needs to work out with pen and paper to see if this works :-)
    assert len(result) == 6
    assert result == [4, 5, 6, 7, 8, 9]

    deleted, saved_node = g.delete(5)
    assert deleted
    result = g.to_list(element=saved_node)
    assert len(result) == 4
    assert result == [6, 7, 8, 9]

    deleted, saved_node = g.delete(9)
    assert deleted
    assert saved_node is None

def test_ordinal():
    g = Graph(str(uuid.uuid4()))
    for i in range(0,10):
        node = g.add(i,i)

    # Move the cursor forward by 5 steps
    g.new_cursor()
    for i in range(0,5):
        obj = g.next()
        assert obj == i

    # Delete an object left of the cursor
    deleted, node = g.delete(2)
    assert deleted
    # Verify that cursor is right of the deleted node 
    assert g.cursor_is_right_of(node)

    # Delete the node where the cursor is set and verify that the cursor is moved to the next position
    deleted, node = g.delete(5)
    assert g.cursor_is_on(node)
    
    # insert an element right of the cursor
    node = g.add(10, 10)
    assert g.cursor_is_left_of(node)

    # insert an element left of the cursor
    node = g.add(-1,-1)
    assert g.cursor_is_right_of(node)

def test_non_default_cursor():
    g = Graph(str(uuid.uuid4()))
    for i in range(0,10):
        g.add(i,i)
    # Get a default cursor and iterate through 5 items
    g.new_cursor()
    for i in range(0,5):
        obj = g.next()
        assert obj == i
    # Get a default cursor and iterate through 5 items
    g.new_cursor(cursor_name='x')
    for i in range(0,5):
        obj = g.next('x')
        assert obj == i
    # Make sure that the cursors are still in the same place
    assert g.next() == 5
    assert g.next() == 6
    assert g.next('x') == 5
    assert g.next('x') == 6
    assert g.next('x') == 7
    g.delete(7)
    assert g.next() == 8
    assert g.next('x') == 8

def test_many_inserts_in_between():
    '''
    The primary purpose of this test is to make sure that the precision of the graph._ordinal function is good enough for handling high number of facts between two facts
    '''
    g = Graph(str(uuid.uuid4()))
    # Increasing this number slows down the tests. But, I ran with 10000
    high = 100
    g.add(0,0)
    g.add(high,high)
    for i in range(1,high):
        g.add(i,i)
    result = g.to_list()
    assert len(result) == high+1
    for i,j in enumerate(result):
        assert j == i

def test_next_elements():
    g = Graph(str(uuid.uuid4()))
    g.new_cursor()
    assert len(g.next_elements()) == 0

    for i in range(0, 10):
        g.add(i, i)
        g.add(i, i)
    
    g.new_cursor()
    for i in range(0, 10):
        result = g.next_elements()
        assert len(result) == 2
        assert [e.ordinal for e in result] == [i, i]

class C:
    def __init__(self, val):
        self.val = val
    def __str__(self):
        return str(self.val)
    def __repr__(self):
        return str(self)
        
def test_comparator_based_insert():
    g = Graph(str(uuid.uuid4()), comparator=lambda obj,other: obj.val - other.val)
    g.add(C(1))
    g.add(C(3))
    g.add(C(0))
    g.add(C(2))
    g.add(C(4))
    g.add(C(-1))
    result = g.to_list()
    assert len(result) == 6
    for i in range(0, len(result)):
        assert i-1 == result[i].val

def test_comparator_disregard_ordinal():
    '''Verify that even if we supply an ordinal, it is not used when a comparator is specified'''
    g = Graph(str(uuid.uuid4()), comparator=lambda obj,other: obj.val - other.val)
    g.add(C(1), 9)
    g.add(C(3), 8)
    g.add(C(0), 7)
    g.add(C(2), 6)
    g.add(C(4), 5)
    g.add(C(-1), 4)
    result = g.to_list()
    assert len(result) == 6
    for i in range(0, len(result)):
        assert i-1 == result[i].val

def test_same_ordinal_ties_preserve_insertion_order():
    # Distinct objects (unlike test_next_elements' identical int placeholders)
    # so insertion order is actually distinguishable in the result.
    g = Graph(str(uuid.uuid4()))
    g.add('a', 5)
    g.add('b', 5)
    g.add('c', 5)
    assert g.to_list() == ['a', 'b', 'c']
    # A later, distinct ordinal still lands after the whole tied run
    g.add('d', 5)
    g.add('e', 10)
    assert g.to_list() == ['a', 'b', 'c', 'd', 'e']

def test_same_ordinal_ties_interleaved_with_other_ordinals():
    g = Graph(str(uuid.uuid4()))
    g.add('a', 1)
    g.add('b', 3)
    g.add('c', 1)   # ties with 'a' at ordinal 1, must land after 'a', before 'b'
    g.add('d', 2)   # new ordinal between the 1-run and the 3-run
    g.add('e', 3)   # ties with 'b' at ordinal 3, must land after 'b'
    assert g.to_list() == ['a', 'c', 'd', 'b', 'e']

def test_delete_tail_of_ordinal_bucket_then_reinsert():
    g = Graph(str(uuid.uuid4()))
    g.add('a', 5)
    node_b = g.add('b', 5)
    g.delete_element(node_b)  # 'b' was the ordinal-5 bucket's tail
    g.add('c', 5)             # must land after 'a', the new tail
    assert g.to_list() == ['a', 'c']

def test_delete_only_element_of_ordinal_then_insert_neighbor():
    g = Graph(str(uuid.uuid4()))
    g.add('a', 1)
    node_b = g.add('b', 5)   # ordinal 5's only element
    g.add('c', 10)
    g.delete_element(node_b)  # ordinal-5 bucket must be dropped entirely
    g.add('d', 5)             # re-introducing ordinal 5 must slot between 'a' and 'c' again
    assert g.to_list() == ['a', 'd', 'c']

def test_last_pointer_tracks_tail_through_adds_and_deletes():
    g = Graph(str(uuid.uuid4()))
    assert g.last is None
    node_a = g.add('a', 1)
    assert g.last is node_a
    node_b = g.add('b', 5)
    assert g.last is node_b
    g.add('c', 3)  # inserted in the middle - tail unchanged
    assert g.last is node_b
    g.delete_element(node_b)
    assert g.last is not None and g.last.obj == 'c'

def test_comparator_ties_preserve_insertion_order():
    # Comparator analogue of test_same_ordinal_ties_preserve_insertion_order:
    # equal-comparing elements must keep insertion order, matching the old
    # linear scan's behavior (it only inserts-before on a strict < 0).
    g = Graph(str(uuid.uuid4()), comparator=lambda obj,other: obj.val - other.val)
    a, b, c = C(5), C(5), C(5)
    g.add(a)
    g.add(b)
    g.add(c)
    assert g.to_list() == [a, b, c]
    d = C(5)
    g.add(d)
    e = C(10)
    g.add(e)
    assert g.to_list() == [a, b, c, d, e]

def test_comparator_delete_tail_of_tied_run_then_reinsert():
    g = Graph(str(uuid.uuid4()), comparator=lambda obj,other: obj.val - other.val)
    node_a = g.add(C(5))
    node_b = g.add(C(5))
    g.delete_element(node_b)  # tail of the value-5 tied run
    node_c = g.add(C(5))      # must land after 'a', the new tail
    assert g.to_list() == [node_a.obj, node_c.obj]

def test_comparator_delete_middle_of_tied_run_removes_correct_element():
    g = Graph(str(uuid.uuid4()), comparator=lambda obj,other: obj.val - other.val)
    node_a = g.add(C(5))
    node_b = g.add(C(5))
    node_c = g.add(C(5))
    g.delete_element(node_b)  # middle of the tied run, not the tail - the
                               # case that needs identity, not just position
    node_d = g.add(C(5))      # must land after 'c', the new tail
    assert g.to_list() == [node_a.obj, node_c.obj, node_d.obj]

def test_comparator_delete_only_element_at_value_then_insert_neighbor():
    g = Graph(str(uuid.uuid4()), comparator=lambda obj,other: obj.val - other.val)
    node_a = g.add(C(1))
    node_b = g.add(C(5))   # value 5's only element
    node_c = g.add(C(10))
    g.delete_element(node_b)
    node_d = g.add(C(5))   # re-introducing value 5 must slot between 1 and 10 again
    assert g.to_list() == [node_a.obj, node_d.obj, node_c.obj]

def test_comparator_call_count_is_logarithmic_not_linear():
    import math
    calls = 0
    def counting_comparator(obj, other):
        nonlocal calls
        calls += 1
        return obj.val - other.val

    g = Graph(str(uuid.uuid4()), comparator=counting_comparator)
    n = 500
    # Strictly increasing insertion order: the adversarial case for the old
    # O(graph size) linear scan, since every insert used to walk the entire
    # list before landing at the end.
    for i in range(n):
        g.add(C(i))
    assert len(g.to_list()) == n

    # O(n log n), not O(n^2): a generous bound, well under n*(n-1)/2
    # (~125000 for n=500, what the old linear scan would cost) but well
    # over n * ceil(log2(n)) (~4500, the binary search's actual cost).
    bound = n * math.ceil(math.log2(n)) * 4
    assert calls <= bound, f"comparator called {calls} times, expected <= {bound}"

def test_key_func_based_insert():
    # key_func analogue of test_comparator_based_insert.
    g = Graph(str(uuid.uuid4()), key_func=lambda obj: obj.val)
    g.add(C(1))
    g.add(C(3))
    g.add(C(0))
    g.add(C(2))
    g.add(C(4))
    g.add(C(-1))
    result = g.to_list()
    assert len(result) == 6
    for i in range(0, len(result)):
        assert i-1 == result[i].val

def test_key_func_disregard_ordinal():
    '''Verify that even if we supply an ordinal, it is not used when key_func is specified'''
    g = Graph(str(uuid.uuid4()), key_func=lambda obj: obj.val)
    g.add(C(1), 9)
    g.add(C(3), 8)
    g.add(C(0), 7)
    g.add(C(2), 6)
    g.add(C(4), 5)
    g.add(C(-1), 4)
    result = g.to_list()
    assert len(result) == 6
    for i in range(0, len(result)):
        assert i-1 == result[i].val

def test_key_func_ties_preserve_insertion_order():
    g = Graph(str(uuid.uuid4()), key_func=lambda obj: obj.val)
    a, b, c = C(5), C(5), C(5)
    g.add(a)
    g.add(b)
    g.add(c)
    assert g.to_list() == [a, b, c]
    d = C(5)
    g.add(d)
    e = C(10)
    g.add(e)
    assert g.to_list() == [a, b, c, d, e]

def test_key_func_delete_tail_of_tied_run_then_reinsert():
    g = Graph(str(uuid.uuid4()), key_func=lambda obj: obj.val)
    node_a = g.add(C(5))
    node_b = g.add(C(5))
    g.delete_element(node_b)  # tail of the value-5 tied run
    node_c = g.add(C(5))      # must land after 'a', the new tail
    assert g.to_list() == [node_a.obj, node_c.obj]

def test_key_func_delete_only_element_at_value_then_insert_neighbor():
    g = Graph(str(uuid.uuid4()), key_func=lambda obj: obj.val)
    node_a = g.add(C(1))
    node_b = g.add(C(5))   # value 5's only element
    node_c = g.add(C(10))
    g.delete_element(node_b)
    node_d = g.add(C(5))   # re-introducing value 5 must slot between 1 and 10 again
    assert g.to_list() == [node_a.obj, node_d.obj, node_c.obj]

def test_key_func_called_once_per_insert_not_per_comparison():
    # The point of key_func over a comparator: O(1) key computations per
    # insert (plus a dict/bisect lookup), not O(log n) pairwise comparisons.
    calls = 0
    def counting_key(obj):
        nonlocal calls
        calls += 1
        return obj.val

    g = Graph(str(uuid.uuid4()), key_func=counting_key)
    n = 500
    for i in range(n):
        g.add(C(i))
    assert len(g.to_list()) == n
    assert calls == n, f"key_func called {calls} times, expected exactly {n}"

def test_graph_rejects_both_comparator_and_key_func():
    import pytest
    with pytest.raises(ValueError):
        Graph(str(uuid.uuid4()), comparator=lambda obj,other: 0, key_func=lambda obj: obj)
