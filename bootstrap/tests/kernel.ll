target triple = "arm64-apple-macosx26.0.0"

define i32 @leaf(i32 %x, i32 %y) nounwind noinline {
entry:
  %a = shl i32 %x, 3
  %b = add i32 %y, 9
  %c = mul i32 %y, 17
  %d = mul i32 %c, %a
  %e = sub i32 %d, %b
  ret i32 %e
}

define i32 @body(i32 %x, i32 %y, ptr %in, ptr %out) nounwind noinline {
entry:
  %early = mul i32 %x, 31
  %late = xor i32 %early, %y
  %a = call i32 @leaf(i32 %x, i32 %y)
  %e = mul i32 %y, 17
  %b = xor i32 %a, %x
  %c = call i32 @leaf(i32 %b, i32 %e)
  %d = mul i32 %late, %c
  store i32 %d, ptr %out
  %v = load i32, ptr %in
  %p = icmp ult i32 %v, %y
  %z = shl i32 %c, 1
  br i1 %p, label %yes, label %no
yes:
  %r = add i32 %z, %v
  ret i32 %r
no:
  ret i32 %v
}

define i32 @recursive(i32 %n) nounwind {
entry:
  %stop = icmp eq i32 %n, 0
  br i1 %stop, label %base, label %again
base:
  ret i32 7
again:
  %i = sub i32 %n, 1
  %next = call i32 @recursive(i32 %i)
  %v = add i32 %n, %next
  ret i32 %v
}

define void @ordered(ptr %a, ptr %b) nounwind {
entry:
  %x = load volatile i32, ptr %a
  %y = add i32 %x, 3
  store atomic i32 %y, ptr %b release, align 4
  fence seq_cst
  %n = load atomic i32, ptr %b acquire, align 4
  store volatile i32 %n, ptr %a
  ret void
}
