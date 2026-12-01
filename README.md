# 🌐 AETHER — HTTP & HTTPS Proxy Server

![Python](https://img.shields.io/badge/Python-3.x-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Networking](https://img.shields.io/badge/Networking-TCP%2FIP-0891B2?style=for-the-badge)
![GUI](https://img.shields.io/badge/GUI-Tkinter-6366F1?style=for-the-badge)
![Project](https://img.shields.io/badge/Project-Computer%20Networks-16A34A?style=for-the-badge)

## 🚀 Project Overview

AETHER is a multithreaded HTTP and HTTPS forward proxy server developed using Python socket programming and client-server architecture.

The application provides a modern graphical interface for forwarding web requests, establishing secure HTTPS tunnels, monitoring network activity, and analyzing HTTP responses.

## ✨ Key Features

- HTTP request forwarding
- HTTPS CONNECT tunneling
- TCP/IP socket communication
- Multithreaded client handling
- Real-time network traffic monitoring
- TLS certificate verification
- Interactive dark-mode dashboards
- HTTP response headers and body analysis
- Request history
- Connection timeout and error handling
- Server start and stop controls

## 🖥️ Application Screenshots

### Server Control Center

![Server Dashboard](AETHER_Server_UI.png)

### Client Request Studio

![Client Dashboard](AETHER_Client_UI.png)

### HTTP Response Headers

![Response Headers](AETHER_Response_Headers.png)

## 🏗️ System Architecture

```mermaid
flowchart LR
    A[Client Application] <-->|TCP/IP| B[Proxy Server]
    B <-->|HTTP / HTTPS| C[Destination Web Server]
```

### HTTP Forwarding

The client sends an HTTP request to the proxy server. The proxy extracts the destination hostname, forwards the request, and returns the web server's response to the client.

### HTTPS Tunneling

The proxy uses the HTTP CONNECT method to establish a TCP tunnel. TLS communication takes place between the client and the destination server without decrypting HTTPS traffic inside the proxy.

## 🛠️ Technologies Used

| Technology | Purpose |
|---|---|
| Python | Core programming language |
| Socket | Network communication |
| Tkinter | Graphical user interface |
| Threading | Concurrent client handling |
| SSL/TLS | Secure HTTPS communication |
| Select | Bidirectional socket monitoring |
| TCP/IP | Network communication |
| HTTP/HTTPS | Web protocols |

## 📂 Project Structure

```text
AETHER/
├── proxyserver.py
├── client.py
├── AETHER_Server_UI.png
├── AETHER_Client_UI.png
├── AETHER_Response_Headers.png
├── .gitignore
└── README.md
```

## ⚙️ Installation and Usage

### Requirements

- Python 3
- Tkinter
- Internet connection for external website testing

No additional third-party Python packages are required.

### Start the Proxy Server

Open a terminal and run:

```bash
python proxyserver.py
```

Click **Start Server**.

Default configuration:

- Host: 127.0.0.1
- Port: 8080

### Start the Client

Open a separate terminal and run:

```bash
python client.py
```

Connect to the proxy, enter a website URL, and click **Send Request**.

## 🧪 Testing

| Test | Result |
|---|---|
| HTTP request forwarding | Passed |
| HTTPS tunneling with Google | Passed |
| Proxy server connectivity | Passed |
| Server shutdown handling | Passed |
| Local HTTP response monitoring | Passed |

External websites may return errors or time out depending on network conditions and server availability.

## 🔐 Security

- Localhost binding by default
- TLS certificate verification
- Restricted HTTPS CONNECT ports
- Request validation
- Bounded worker threads
- No HTTPS traffic decryption inside the proxy

## 🎓 Learning Outcomes

This university Computer Networks project provided practical experience in:

- Network programming
- Client-server architecture
- TCP/IP communication
- HTTP and HTTPS protocols
- Secure communication
- Multithreading
- GUI development
- Network troubleshooting

## 🔮 Future Improvements

- Request cancellation
- Advanced traffic analytics
- Configurable request deadlines
- Improved response caching
- Enhanced network diagnostics

## 👨‍💻 Developer

**Muhammad Fahad Muzamil**

Software Engineering Student

Passionate about software development, computer networks, and building practical technology solutions.

---

⭐ If you find this project useful, consider starring the repository.

**AETHER — Engineering the Connection Between Clients and the Web.**
