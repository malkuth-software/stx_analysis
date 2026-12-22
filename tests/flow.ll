; Small typed IR fixture. Body number and position are discovered through
; the source map, including a direct call, an opaque edge and a back edge.
target datalayout = "e-p:64:64-i64:64-n32:64"

define internal i32 @bounded(i32 %v) nounwind willreturn memory(none) {
entry:
  %n = mul i32 %v, 2
  ret i32 %n
}

define i32 @caller(ptr %table, i32 %seed) nounwind {
entry:
  %a = load i32, ptr %table
  %b = call i32 @bounded(i32 %seed)
  %c = load i32, ptr %table
  %r = add i32 %b, %c
  %total = add i32 %a, %r
  ret i32 %total
}

declare i32 @not_available(i32) nounwind willreturn

define i32 @external_path(i32 %v, ptr %p) nounwind {
entry:
  %a = call i32 @not_available(i32 %v)
  %b = add i32 %v, 17
  %c = load i32, ptr %p
  %d = add i32 %a, %b
  %result = add i32 %d, %c
  ret i32 %result
}

define internal i32 @selection(i32 %x, i1 %which) nounwind {
entry:
  br i1 %which, label %on, label %off
on:
  %n = add i32 %x, 12
  br label %exit
off:
  %m = mul i32 %x, 2
  br label %exit
exit:
  %z = phi i32 [ %n, %on ], [ %m, %off ]
  ret i32 %z
}

define i32 @self(i32 %x) {
entry:
  %r = call i32 @self(i32 %x)
  ret i32 %r
}

define i32 @parent(i32 %x, i1 %which) nounwind {
entry:
  %a = call i32 @selection(i32 %x, i1 %which)
  %b = call i32 @selection(i32 %a, i1 %which)
  ret i32 %b
}

define i32 @exchange(i32 %x, i32 %y, i32 %n) nounwind {
entry:
  br label %loop
loop:
  %a = phi i32 [ %x, %entry ], [ %b, %loop ]
  %b = phi i32 [ %y, %entry ], [ %a, %loop ]
  %k = phi i32 [ %n, %entry ], [ %next, %loop ]
  %next = sub i32 %k, 1
  %done = icmp eq i32 %next, 0
  br i1 %done, label %exit, label %loop
exit:
  %r = sub i32 %a, %b
  ret i32 %r
}
