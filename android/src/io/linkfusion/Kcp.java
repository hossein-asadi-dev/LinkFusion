package io.linkfusion;
import java.io.IOException;

final class Kcp {
    static { System.loadLibrary("lf-kcp"); }
    interface Sink { void send(byte[] data); }
    private final Sink sink;
    private long handle;
    private native long create(int conv);
    private native void update(long ptr, int now);
    private native int push(long ptr, byte[] data, boolean incoming);
    private native byte[] read(long ptr);
    private native int backlog(long ptr);
    private native void destroy(long ptr);
    private void emit(byte[] data) { sink.send(data); }

    Kcp(int conv, Sink sink) {
        this.sink = sink;
        handle = create(conv);
        if (handle == 0) throw new OutOfMemoryError();
    }
    void send(byte[] data) throws IOException {
        if (push(handle, data, false) < 0) throw new IOException("KCP send failed");
    }
    void input(byte[] data) throws IOException {
        if (push(handle, data, true) < 0) throw new IOException("Invalid KCP frame");
    }
    byte[] read() { return read(handle); }
    int backlog() { return backlog(handle); }
    void tick(long now) { update(handle,(int)now); }
    void close() { if (handle != 0) destroy(handle); handle=0; }
}
