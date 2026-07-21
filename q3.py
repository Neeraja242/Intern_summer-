import sys
input=sys.stdin.readline

g=int(input())
n=int(input())
d=sorted([(float(a),int(b)) for _ in range(n) for a,b in [input().split()]],reverse=True)

tp=fp=0
P,R=[],[]
for _,t in d:
    tp+=t
    fp+=1-t
    P.append(tp/(tp+fp))
    R.append(tp/g if g else 0)

ap=sum(max([p for p,r in zip(P,R) if r>=i/10]or[0]) for i in range(11))/11
print(f"{ap:.1f}" if ap==1 else f"{ap:.6f}")