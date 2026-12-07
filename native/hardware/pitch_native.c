/* Native YIN estimator for mono S32_LE input; no audio or MIDI device access. */
#include <errno.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

static double score(const double *v,int hi,int j){if(j<1||j>=hi)return v[j];double a=v[j-1],b=v[j],c=v[j+1],d=a-2*b+c;return d>1e-15?fmax(0,b-(a-c)*(a-c)/(8*d)):b;}
int main(int argc,char **argv){
 if(argc!=2){fprintf(stderr,"usage: pitch_native SAMPLE_RATE < mono-s32le\n");return 2;}
 char *end;errno=0;long rate=strtol(argv[1],&end,10);if(errno||*end||rate<8000||rate>192000)return 2;
 enum { MAX_SAMPLES=192000 };int32_t *raw=malloc((MAX_SAMPLES+1u)*sizeof(*raw));if(!raw)return 3;
 size_t bytes=fread(raw,1,(MAX_SAMPLES+1u)*sizeof(*raw),stdin),n=bytes/sizeof(*raw);if(ferror(stdin)||bytes%sizeof(*raw)||n<32||n>MAX_SAMPLES){free(raw);fprintf(stderr,"invalid audio sample count\n");return 2;}
 double *x=malloc(n*sizeof(*x));if(!x){free(raw);return 3;}double mean=0;unsigned clipped=0;
 for(size_t i=0;i<n;i++){x[i]=(double)raw[i]/2147483648.;mean+=x[i];if(fabs(x[i])>=.999)clipped++;}free(raw);mean/=n;double energy=0;
 for(size_t i=0;i<n;i++){x[i]-=mean;energy+=x[i]*x[i];}double rms=sqrt(energy/n);
 if(rms<.008){printf("{\"hz\":null,\"confidence\":0,\"rms\":%.8f,\"reason\":\"signal missing or too quiet\"}\n",rms);free(x);return 0;}
 if((double)clipped/n>.03){printf("{\"hz\":null,\"confidence\":0,\"rms\":%.8f,\"reason\":\"input clipping\"}\n",rms);free(x);return 0;}
 int lo=(int)(rate/1500.);if(lo<2)lo=2;int hi=(int)(rate/45.);if(hi>(int)(n/2)-1)hi=(int)(n/2)-1;
 if(hi<=lo){free(x);return 2;}size_t len=n-(size_t)hi;double *cmnd=calloc((size_t)hi+1,sizeof(*cmnd));if(!cmnd){free(x);return 3;}
 cmnd[0]=1;double running=0;
 for(int lag=1;lag<=hi;lag++){double sum=0;for(size_t i=0;i<len;i++){double d=x[i]-x[i+(size_t)lag];sum+=d*d;}running+=sum;cmnd[lag]=running>1e-18?sum*lag/running:1.;}
 int chosen=0;for(int lag=lo;lag<hi;lag++)if(cmnd[lag]<.15){while(lag+1<=hi&&cmnd[lag+1]<cmnd[lag])lag++;chosen=lag;break;}
 if(!chosen){double best=1;for(int i=lo;i<=hi;i++)if(cmnd[i]<best)best=cmnd[i];printf("{\"hz\":null,\"confidence\":%.8f,\"rms\":%.8f,\"reason\":\"no stable periodic signal\"}\n",fmax(0,1-best),rms);free(cmnd);free(x);return 0;}
 int center=chosen*2,left=(int)(center*.96),right=(int)(center*1.04)+1;if(left<chosen+1)left=chosen+1;if(right>hi-1)right=hi-1;
 if(left<=right){int candidate=left;for(int j=left+1;j<=right;j++)if(cmnd[j]<cmnd[candidate])candidate=j;double a=score(cmnd,hi,chosen),b=score(cmnd,hi,candidate);if(a>.01&&b<a*.35&&a-b>.01)chosen=candidate;}
 double delta=0;if(chosen>=1&&chosen<hi){double a=cmnd[chosen-1],b=cmnd[chosen],c=cmnd[chosen+1],den=a-2*b+c;if(fabs(den)>1e-15)delta=fmax(-.5,fmin(.5,.5*(a-c)/den));}
 double hz=rate/(chosen+delta);if(hz<45||hz>1500)printf("{\"hz\":null,\"confidence\":0,\"rms\":%.8f,\"reason\":\"frequency outside measurement range\"}\n",rms);
 else printf("{\"hz\":%.8f,\"confidence\":%.8f,\"rms\":%.8f,\"reason\":\"\"}\n",hz,fmax(0,fmin(1,1-cmnd[chosen])),rms);
 free(cmnd);free(x);return 0;
}
