package io.linkfusion;

import java.util.HashMap;

/** Mux-thread only. Estimate completion time in ms using delivered bytes/ms. */
final class PathLoad {
    private final HashMap<Integer,Integer> outstanding=new HashMap<>();
    private int inFlight, delivered;
    private double rate=350, latency=-1;
    private long start, lastSend=-1;

    void probe(long ms) {
        latency=latency<0?ms:0.8*latency+0.2*ms;
    }

    void sent(int seq,int bytes,long now) {
        if(outstanding.isEmpty() && (lastSend<0 || now-lastSend>500)){
            start=now;
            delivered=0;
        }
        lastSend=now;
        outstanding.put(seq,bytes);
        inFlight+=bytes;
    }

    void ack(int seq,long now) {
        Integer bytes=outstanding.remove(seq);
        if(bytes==null)return;
        inFlight-=bytes;
        delivered+=bytes;
        long elapsed=now-start;
        if(elapsed>=150 && delivered>=16384){
            double sample=Math.max(32,Math.min(12500,(double)delivered/elapsed));
            rate=0.65*rate+0.35*sample;
            start=now;
            delivered=0;
        }
    }

    double cost(boolean live,int backlog,int bytes,long now) {
        if(!live || backlog>=384 || outstanding.size()>=512)return Double.POSITIVE_INFINITY;
        // Occasionally sample a recovered path even if its old rate was low.
        if(inFlight==0 && backlog<4 && bytes>=1024 && now-lastSend>=750)return 0;
        double rtt=latency<0?60:latency;
        return rtt/2+(Math.max(inFlight,backlog*900)+bytes)/rate;
    }
}
