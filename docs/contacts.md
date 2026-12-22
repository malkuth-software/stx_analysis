# Higher-degree filters on one-sided constraints

This note tests an extension of a degree-two return. It uses an independent scalar experiment. No collision geometry, friction, time integration or rendering is involved. The [linear polynomial derivation](experiments.md) fixes p(0) = 1 and p(1) = 0. It improves the linear worst case with every degree. Clipping changes the problem.

## An energy counterexample

Take one central unit mass with N leaves of unit mass. Orient the rows so the differences are positive. Normalize each difference by √(N+1). Then H = A Aᵀ = (I + 11ᵀ)/(N+1). It has eigenvalue one on constant rows and x = 1/(N+1) on their orthogonal complement. All initial observations are strictly positive. Take k differences equal to 1, and the other N−k differences equal to e = 0.001. Subtracting the mean incident velocity leaves those differences unchanged.

Apply L(H) with L(x) = (1−p(x))/x and clip at zero. Put l = L(1/(N+1)) and m = (k+(N−k)e)/N. Before the common normalization, the two impulse levels are

```text
b = l + (1−l)m
d = le + (1−l)m
```

For N = 63, k = 36, b is positive and d is negative at degrees two through four. Only the k entries survive. Write f = Au and y for the projected impulse. The new velocity is u − Aᵀy. Its squared norm changes by ||Aᵀy||² − 2〈f,y〉. The quotient ||Aᵀy||² / 〈f,y〉 equals b(k+1)/(N+1). The energy therefore increases exactly when this quotient exceeds two.

| Degree | Quotient | Outgoing / incoming energy |
|---:|---:|---:|
| 2 | 1.21602 | 0.94099 |
| 3 | 2.15729 | 1.02100 |
| 4 | 3.36025 | 1.28291 |

The failure extends to every degree m′ ≥ 3 in this family. For n = 2m′+1 and a = cos(π/(2n)), the expansion of the odd Chebyshev polynomial at zero gives L(0) = (n²−1)a²/6. For even N, k = N/2 and fixed e = 0.001 the quotient tends to [1+e+(1−e)L(0)]/4. Even at degree three the limit exceeds two and grows thereafter. The low entries are negative in the limit. Continuity gives a finite star with the same signs and a strict energy increase. This applies to the direct polynomial followed by one positive projection. It says nothing adverse about the original quadratic.

## A fixed-work alternative

Spend additional operator evaluations **after** projection. Given y ≥ 0, let r = f−Hy, s = max(0,r) and update y to y+s. Reobserve once more if the work budget permits. Each stage costs one application of H. No search or convergence test is involved.

Whenever 0 ≤ H ≤ I in the symmetric matrix order, the change in squared velocity norm of that step is

```text
−2〈r,s〉 + 〈s,Hs〉 ≤ −||s||².
```

Also r ≤ s componentwise. Hence max(0,r−Hs) ≤ max(0,(I−H)s) componentwise. Its norm is at most ||s|| because I−H is a contraction. Both guarantees hold even after a prior clipping. They preserve a bound inherited from an earlier stage. They do not guarantee a strict improvement for every input. An isolated direction already corrected stays at rest.

## Equal operator budgets

Run `python3 -B bench/contacts.py --seed 35017 --count 1024`. For each of four families, use 1,024 small systems with 8–64 masses. Edge normalization divides by the square root of the sum of endpoint degrees. Cauchy–Schwarz bounds the squared incident sum at each vertex by its degree times the incident squared coefficients. Summing by edge proves H ≤ I. Each method below uses three sparse operator applications before the final delivery. The table reports the mean positive residual norm divided by incident velocity norm. Lower is better.

| Scalar graph | Direct degree four | Quadratic plus two observations |
|---|---:|---:|
| Random chain | 0.04855 | 0.03296 |
| Sorted chain | 0.05421 | 0.06050 |
| Hub | 0.13027 | 0.11936 |
| Mesh-like links | 0.06037 | 0.03595 |

The direct quartic added energy on 64 hub cases. The reobserved quadratic added energy on none of the 4,096 inputs. The sorted chain favored the direct filter on residual. [Raw summaries and the explicit star](../evidence/contacts.json) include maxima and the count of clipping events. Equal sparse evaluation counts do not establish equal runtime. The scheduler uses a priority signal and a discrete validator. These mechanical energy inequalities do not imply compiler-speed guarantees.
