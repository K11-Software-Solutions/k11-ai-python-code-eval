# Unique words lose their order

`unique_words("b a b c")` returns `["a", "b", "c"]`: the words come back sorted alphabetically. It must return each lowercase word once, in the order it first appears: `["b", "a", "c"]`.
