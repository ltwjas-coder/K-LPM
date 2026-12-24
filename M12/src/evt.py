"""EVT. One lock serializes arrival snapshots, first-token publication and completion."""
from threading import Lock
from time import monotonic_ns
from router import require

class Journal:
    def __init__(self,clock=monotonic_ns):
        self.lock=Lock()
        self.clock=clock
        self.events=[]
        self.live={}
        self.used=set()
        self.errors=[]
    def register(self,i,side):
        # caller holds lock from decision cut through registration
        require(i not in self.used and side in (0,1),'duplicate or invalid registration')
        self.used.add(i)
        self.live[i]=[side,False]
    def publish(self,i,kind,stamp,success=None):
        with self.lock:
            if (i not in self.live or kind not in ('first','done') or
                    (kind=='first' and self.live[i][1])):
                self.errors.append([i,kind])
                return
            side,seen=self.live[i]
            if kind=='first':self.live[i][1]=True
            else:
                if success and not seen:self.errors.append([i,'missing first'])
                del self.live[i]
            self.events.append([len(self.events),i,side,kind,stamp,self.clock(),success])
    def mark(self,i):
        def callback(phase):
            stamp=self.clock()
            if phase==1:self.publish(i,'first',stamp)
            return stamp
        return callback
