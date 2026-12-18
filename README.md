# AudiCard 
Sistema de trancrição de audio em relatos, armazenamento de relatos em cards e biblioteca de conhecimento para uso corporativo. 

## Como funciona?
O usuário tem duas interfaces:  
1. **Audio-Transcriber** 🗣️ : o usuário fala ou envia uma gravação de audio. Esse input é tratado pela LLM do Ollama AI para converter o audio em texto. Depois envia para o Knowledge-Hub.  
2. **Knowledge-Hub** 💻: o ambiente onde encontram-se os relatos do usuário em formato de cards. Esses cardas podem ser compartilhados entre outros usuários, adicionados em coleções e taxonomizados com seus vocabulários para auxiliar em buscas inteligentes por relatos do hub.

## Tecnologias utilizadas
* Python
* FastAPI (back-end)
* Streamlit (front-end)
* MySQL (database)
* Ollama 3.2 (LLM)

Projeto em desenvolvimento 🚧
