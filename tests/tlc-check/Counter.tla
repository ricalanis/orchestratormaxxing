---- MODULE Counter ----
EXTENDS Naturals, Caps
CONSTANT Cycle
VARIABLES x, label
vars == <<x, label>>
Init == x = 0 /\ label = "counter"
Inc == x < Limit /\ x' = x + 1 /\ UNCHANGED label
Reset == Cycle /\ x = Limit /\ x' = 0 /\ UNCHANGED label
Next == Inc \/ Reset
Spec == Init /\ [][Next]_vars /\ WF_vars(Next)
Bounded == x <= Limit
Small == x < Limit
AlwaysSmall == []Small
InitialFailure == x > 0
EventuallyDone == <>[] (x = Limit)
====
