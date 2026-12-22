define i32 @select_key(i32 %n) {
start:
  switch i32 %n, label %default [ i32 3, label %three
                                 i32 9, label %nine ]
three:
  ret i32 30
nine:
  ret i32 90
default:
  ret i32 %n
}
