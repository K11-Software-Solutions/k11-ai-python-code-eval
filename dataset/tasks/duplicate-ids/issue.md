# Repeated IDs are reported more than once

`duplicates([1, 2, 1, 1, 3, 2])` returns `[1, 1, 2]`: an ID that appears three times is reported twice. It must return each ID that appears more than once exactly once, in the order its second occurrence is seen: `[1, 2]`. Lists can hold tens of thousands of IDs.
