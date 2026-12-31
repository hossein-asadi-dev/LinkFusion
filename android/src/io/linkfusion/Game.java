package io.linkfusion;

import java.nio.ByteBuffer;
import java.security.SecureRandom;
import java.util.Arrays;
import java.util.Map;
import java.util.concurrent.ArrayBlockingQueue;

final class Game {
    private final long token=new SecureRandom().nextLong();
    private final ArrayBlockingQueue<Bond.Packet> queue=new ArrayBlockingQueue<>(128);
    private final long[][] seen=new long[2][4096];
    private final long[] highest=new long[2];
    private long sequence;
    final long[] sent=new long[2], received=new long[2];
    long duplicates;

    static boolean eligible(byte[] packet){
        int pos=packet[0]==0?5:17;
        int port=(packet[pos]&255)*256+(packet[pos+1]&255);
        return port!=53 && packet.length<=1429;
    }
    void send(int id,byte[] packet){
        queue.offer(new Bond.Packet(id,packet));
    }
    // Only the mux thread touches the physical sockets and their nonce counters.
    void flush(Bond.Lane[] lanes){
        for(int i=0;i<32;i++){
            Bond.Packet p=queue.poll();
            if(p==null)return;
            byte[] data=ByteBuffer.allocate(21+p.bytes.length).put((byte)'G')
                .putLong(token).putLong(++sequence).putInt(p.index).put(p.bytes).array();
            for(Bond.Lane lane:lanes)if(lane.live()){
                lane.transmit(data);
                sent[lane.index]++;
            }
        }
    }
    void receive(byte[] b,Map<Integer,Bond.Flow> flows,int lane){
        ByteBuffer h=ByteBuffer.wrap(b);
        h.get();
        if(h.getLong()!=token)return;
        long number=h.getLong();
        int origin=(int)(number&1);
        long seq=number>>>1;
        int slot=(int)(seq&4095);
        received[lane]++;
        if(seq==0 || seq<=highest[origin]-4096 || seen[origin][slot]==seq){
            duplicates++;
            return;
        }
        highest[origin]=Math.max(highest[origin],seq);
        seen[origin][slot]=seq;
        Bond.Flow f=flows.get(h.getInt());
        if(f!=null)f.receive(Arrays.copyOfRange(b,21,b.length));
    }
}
