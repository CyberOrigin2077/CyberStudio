    Body(int a, int b, int c, const V* rest, double compliance, double mass) {
        nx=a;ny=b;nz=c;int n=a*b*c;
        x.assign(rest,rest+n);inv.assign(n,double(n)/mass); v.assign(n,{});
        for(int k=0;k<nz;k++)for(int j=0;j<ny;j++)for(int i=0;i<nx;i++) {
            int a=id(i,j,k),b=a+1,c1=a+nx,d=a+nx*ny;
            if(i+1<nx) edge(a,b,compliance);
            if(j+1<ny) edge(a,c1,compliance);
            if(k+1<nz) edge(a,d,compliance);
            if(i+2<nx) edge(a,a+2,7*compliance);
            if(j+2<ny) edge(a,a+2*nx,7*compliance);
            if(j+1<ny&&k+1<nz){edge(a,d+nx,2*compliance);edge(c1,d,2*compliance);}
            if(i+1<nx&&j+1<ny){edge(a,c1+1,2*compliance);edge(b,c1,2*compliance);}
            if(i+1<nx&&k+1<nz){edge(a,d+1,2*compliance);edge(b,d,2*compliance);}
            if(i+1<nx&&j+1<ny&&k+1<nz){
                int e=c1+1,f=d+1,g=d+nx,h=d+nx+1;
                edge(a,h,3*compliance);
                tet(a,b,e,h);tet(a,e,c1,h);tet(a,c1,g,h);tet(a,g,d,h);tet(a,d,f,h);tet(a,f,b,h);
            }
        }
    }
    // Unilateral volume barrier. Added on top of the STRING elastic projector;
    // active only near inversion, to keep the material chart locally oriented.
    void preserve(int max_passes){
        for(int r=0;r<max_passes;r++){
            int active=0;
            for(auto& t:tets){
                const V a=x[t.j]-x[t.i],b=x[t.k]-x[t.i],c=x[t.l]-x[t.i];
                const V g1=cross(b,c)/6;
                const double vol=dot(a,g1),J=vol/t.rest;
                if(J>=.28)continue;
                const V g2=cross(c,a)/6,g3=cross(a,b)/6,g0=(g1+g2+g3)*-1.;
                const double dl=(.305*t.rest-vol)/(norm2(g0)+norm2(g1)+norm2(g2)+norm2(g3)+1e-30);
                x[t.i]+=g0*dl;x[t.j]+=g1*dl;x[t.k]+=g2*dl;x[t.l]+=g3*dl;active++;
            }
            if(active==0)break;
        }
    }
    void run(int F,int S,int passes,int sub,const V* ctrl,const double* weight,const V* bones,
             const double* radii,double damping,double coupled,V* out,double* checks){
        int n=x.size(); const double dt=.033216/sub, decay=std::exp(-dt*damping);
        vector<V> target(n),cc(S);vector<double>w(n);
        x.assign(ctrl,ctrl+n);
        for(int f=0;f<F;f++){
            int h=max(0,f-1);double contacts=0;
            for(int l=f==0?-sub*2:0;l<sub;l++){
                double t=(l+1.)/sub;
                old=x;
                for(int i=0;i<n;i++){
                    target[i]=ctrl[f*n+i]*t+ctrl[h*n+i]*(1-t);
                    w[i]=weight[f*n+i]*coupled;
                    v[i]=(v[i]+gravity*dt)*decay;
                    x[i]+=v[i]*dt;
                }
                for(int k=0;k<S;k++)cc[k]=bones[f*S+k]*t+bones[h*S+k]*(1-t);
                for(auto& e:edges)e.lambda=0;
                for(auto& t:tets)t.lambda=0;
                for(int it=0;it<passes;it++){
                    for(int i=0;i<n;i++){
                        x[i]+=(target[i]-x[i])*w[i];
                    }
                    if(it==0||it==passes-2){
                     for(int i=0;i<n;i++){
                        double deepest=0;V corr{};
                        for(int k=0;k<S;k++){
                            V d=x[i]-cc[k]; double r=radii[k],q=norm2(d);
                            if(q>=r*r||q<1.e-16)continue;
                            double dist=std::sqrt(q);
                            if(r-dist>deepest){deepest=r-dist;corr=d*((r-dist)/dist);}
                        }
                        if(deepest>0){x[i]+=corr*.77;contacts++;}
                     }
                    }
                    project(dt);preserve(it==passes-1 ? 160 : 2);
                }
                for(int i=0;i<n;i++){
                    v[i]=(x[i]-old[i])/dt;
                    if(norm2(v[i])>4.)v[i]*=2./len(v[i]);
                }
            }
            double minV=1e8,vol=0.,restVol=0.,neg=0.;
            for(auto& t:tets){
                double u=this->vol(t.i,t.j,t.k,t.l)/t.rest;
                minV=min(minV,u);vol+=u*std::abs(t.rest);restVol+=std::abs(t.rest);
                if(u<0)neg++;
            }
            checks[4*f]=minV;checks[4*f+1]=vol/restVol;checks[4*f+2]=neg/tets.size();checks[4*f+3]=contacts;
            std::copy(x.begin(),x.end(),out+n*f);
        }
    }
