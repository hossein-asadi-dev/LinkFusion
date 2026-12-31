package io.linkfusion;

public class PathLoadTest {
    public static void main(String[] args) {
        PathLoad a=new PathLoad(), b=new PathLoad();
        a.probe(20); b.probe(80);
        assert a.cost(true,0,500,0)<b.cost(true,0,500,0);
        assert Double.isInfinite(a.cost(false,0,100,0));
        assert Double.isInfinite(a.cost(true,384,100,0));
        a.sent(1,64000,0);
        assert a.cost(true,0,100,1)>b.cost(true,0,100,1);
        a.ack(1,160);
        double after=a.cost(true,0,500,160);
        a.ack(1,170);
        assert a.cost(true,0,500,170)==after;
        a=new PathLoad(); b=new PathLoad();
        for(int i=0;i<8;i++){
            a.sent(i,80000,i*200); b.sent(i,20000,i*200);
            a.ack(i,i*200+200); b.ack(i,i*200+200);
        }
        assert a.cost(true,0,16384,1600)<b.cost(true,0,16384,1600);
        assert b.cost(true,0,16384,2600)==0;
        assert a.cost(true,100,16384,1600)>b.cost(true,0,16384,1600);
        System.out.println("PathLoad OK");
    }
}
