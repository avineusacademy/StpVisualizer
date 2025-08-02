import streamlit as st
import networkx as nx
from pyvis.network import Network
import tempfile
import os
import time

st.write("Streamlit version:", st.__version__)

# MAC generator for demo (fixed for reproducibility)
def generate_mac(index):
    return f"00:00:00:00:00:{index:02x}"

def bridge_id_cmp(id1, id2):
    if id1[0] < id2[0]:
        return -1
    elif id1[0] > id2[0]:
        return 1
    else:
        return -1 if id1[1] < id2[1] else (1 if id1[1] > id2[1] else 0)

class BPDU:
    def __init__(self, root_id, cost, sender_id, sender_port):
        self.root_id = root_id
        self.cost = cost
        self.sender_id = sender_id
        self.sender_port = sender_port

    def better_than(self, other):
        if bridge_id_cmp(self.root_id, other.root_id) < 0:
            return True
        elif self.root_id == other.root_id:
            if self.cost < other.cost:
                return True
            elif self.cost == other.cost:
                if bridge_id_cmp(self.sender_id, other.sender_id) < 0:
                    return True
                elif self.sender_id == other.sender_id:
                    if self.sender_port < other.sender_port:
                        return True
        return False

    def __repr__(self):
        return f"BPDU(root={self.root_id}, cost={self.cost}, sender={self.sender_id}, port={self.sender_port})"

# Define Port States and timers (in simulation steps)
PORT_STATES = ['Blocking', 'Listening', 'Learning', 'Forwarding']
STATE_TIMERS = {
    'Blocking': 1,   # Number of simulation steps to stay in Blocking before Listening
    'Listening': 2,  # Steps in Listening before Learning
    'Learning': 2,   # Steps in Learning before Forwarding
    'Forwarding': 9999  # Stay Forwarding indefinitely in this sim
}

class Switch:
    def __init__(self, name, priority=32768, mac=None):
        self.name = name
        self.priority = priority
        self.mac = mac or generate_mac(int(name.strip('S')))
        self.bridge_id = (priority, self.mac)
        self.ports = {}  # neighbor_name: {'cost': int, 'role': str, 'state': str, 'state_timer': int, ...}
        self.root_id = self.bridge_id
        self.root_path_cost = 0
        self.root_port = None
        self.bpdus = {}
        self.msg_to_send = {}

    def send_initial_bpdus(self):
        for nbr, port_info in self.ports.items():
            bpdu = BPDU(self.root_id, self.root_path_cost, self.bridge_id, nbr)
            self.msg_to_send[nbr] = bpdu

    def receive_bpdu(self, port, bpdu):
        self.bpdus[port] = bpdu

    def process_bpdus(self):
        updated = False
        best_bpdu = BPDU(self.root_id, self.root_path_cost, self.bridge_id, self.name)
        best_port = None
        for port, bpdu in self.bpdus.items():
            total_cost = bpdu.cost + self.ports[port]['cost']
            candidate_bpdu = BPDU(bpdu.root_id, total_cost, bpdu.sender_id, port)
            if candidate_bpdu.better_than(best_bpdu):
                best_bpdu = candidate_bpdu
                best_port = port

        if bridge_id_cmp(best_bpdu.root_id, self.root_id) < 0 or (best_bpdu.root_id == self.root_id and best_bpdu.cost < self.root_path_cost):
            self.root_id = best_bpdu.root_id
            self.root_path_cost = best_bpdu.cost
            self.root_port = best_port
            updated = True

        # Default all ports to Designated Port, Blocking state initially
        for port, info in self.ports.items():
            info['role'] = 'Designated Port'
            # For initial blocking state on ports that aren't root/designated
            info.setdefault('state_timer', 0)
            info['designated_root'] = self.root_id
            info['designated_cost'] = self.root_path_cost
            info['designated_switch'] = self.bridge_id
            info['designated_port'] = port

        # Root port role and state forward immediately
        if self.root_port:
            root_port_info = self.ports[self.root_port]
            root_port_info['role'] = 'Root Port'
            if root_port_info['state'] != 'Forwarding':
                root_port_info['state'] = 'Forwarding'
                root_port_info['state_timer'] = STATE_TIMERS['Forwarding']

        # Determine alternate (blocking) ports
        for port, info in self.ports.items():
            if port == self.root_port:
                continue
            # Check neighbor bridge_id; block port if neighbor better bridge id
            if bridge_id_cmp(switches[port].bridge_id, self.bridge_id) < 0:
                if info['role'] != 'Alternate Port':
                    info['role'] = 'Alternate Port'
                    # Start Blocking state timer (if not started)
                    if info.get('state') != 'Blocking':
                        info['state'] = 'Blocking'
                        info['state_timer'] = STATE_TIMERS['Blocking']
            else:
                # This port is designated port - forwarding state (unless timers apply)
                if info['state'] not in ['Learning', 'Forwarding']:
                    info['state'] = 'Forwarding'
                    info['state_timer'] = STATE_TIMERS['Forwarding']

        self.send_initial_bpdus()
        return updated

    def advance_port_states(self):
        # Advance timers and state transitions for ports that are blocking, listening, learning
        for port, info in self.ports.items():
            if info['state'] in ['Blocking', 'Listening', 'Learning']:
                info['state_timer'] -= 1
                if info['state_timer'] <= 0:
                    current_state = info['state']
                    next_state_idx = PORT_STATES.index(current_state) + 1
                    if next_state_idx < len(PORT_STATES):
                        next_state = PORT_STATES[next_state_idx]
                        info['state'] = next_state
                        info['state_timer'] = STATE_TIMERS[next_state]
                    else:
                        info['state'] = 'Forwarding'
                        info['state_timer'] = STATE_TIMERS['Forwarding']

def create_network_graph(switches):
    G = nx.Graph()
    for sw in switches.values():
        G.add_node(sw.name)
    for sw in switches.values():
        for nbr in sw.ports.keys():
            if not G.has_edge(sw.name, nbr):
                G.add_edge(sw.name, nbr)
    return G

def draw_network(switches, title=""):
    g = Network(height="450px", width="100%", directed=False)
    g.barnes_hut()
    g.toggle_physics(True)

    for sw in switches.values():
        label = f"{sw.name}\nPriority:{sw.priority}\nRoot: {sw.root_id == sw.bridge_id}"
        color = 'red' if sw.root_id == sw.bridge_id else 'lightblue'
        g.add_node(sw.name, label=label, color=color, shape='ellipse')

    added = set()
    for sw in switches.values():
        for nbr, info in sw.ports.items():
            if (sw.name, nbr) in added or (nbr, sw.name) in added:
                continue
            role_sw = info['role']
            state_sw = info['state']
            title = f"{sw.name} port: {role_sw} ({state_sw})"
            if state_sw == 'Forwarding':
                color = 'green'
            elif state_sw == 'Learning':
                color = 'orange'
            elif state_sw == 'Listening':
                color = 'yellow'
            else:  # Blocking and others
                color = 'gray'
            g.add_edge(sw.name, nbr, title=title, color=color, width=3)
            added.add((sw.name, nbr))

    g.show_buttons(filter_=['physics'])
    return g

def initialize_switches(num_switches, priorities, selected_links, costs):
    sws = {}
    for i in range(1, num_switches + 1):
        name = f"S{i}"
        p = priorities[i-1]
        sw = Switch(name, priority=p)
        sws[name] = sw

    for (a,b), cost in costs.items():
        sws[a].ports[b] = {'cost': cost, 'role': 'Designated Port', 'state': 'Blocking', 'state_timer': STATE_TIMERS['Blocking'],
                        'designated_root': None, 'designated_cost': None,
                        'designated_switch': None, 'designated_port': None}
        sws[b].ports[a] = {'cost': cost, 'role': 'Designated Port', 'state': 'Blocking', 'state_timer': STATE_TIMERS['Blocking'],
                        'designated_root': None, 'designated_cost': None,
                        'designated_switch': None, 'designated_port': None}
    return sws

def simulate_stp_step(switches):
    # Step 1: Each switch sends BPDU on all ports
    for sw in switches.values():
        sw.send_initial_bpdus()

    # Step 2: Deliver BPDUs to neighbors
    for sw in switches.values():
        for nbr, bpdu in sw.msg_to_send.items():
            switches[nbr].receive_bpdu(sw.name, bpdu)

    # Step 3: Each switch processes received BPDUs, updates root info and port roles
    updated = False
    for sw in switches.values():
        if sw.process_bpdus():
            updated = True

    # Step 4: Advance port state timers and transition states
    for sw in switches.values():
        sw.advance_port_states()

    return updated

# --- Streamlit UI ---

st.title("STP Simulation with Automatic Animation & Port State Timers")

with st.expander("STP Port States Explanation", expanded=True):
    st.markdown("""
    - **Blocking**: The port does not forward frames or learn MAC addresses. It listens for BPDUs to detect loops.
    - **Listening**: The port prepares to forward frames by processing BPDUs but still does not forward or learn MAC addresses.
    - **Learning**: The port learns MAC addresses to update the switching table but does not yet forward frames.
    - **Forwarding**: The port forwards frames and learns MAC addresses, fully participating in network traffic.
    """)

num_switches = st.sidebar.slider("Number of Switches", min_value=3, max_value=6, value=3)

priorities = []
for i in range(1, num_switches + 1):
    p = st.sidebar.number_input(f"Priority for S{i}", min_value=0, max_value=65535, value=32768)
    priorities.append(p)

# Link selection UI
st.sidebar.write("Select Links (edges) between switches:")
possible_links = []
for i in range(1, num_switches + 1):
    for j in range(i+1, num_switches + 1):
        possible_links.append((f"S{i}", f"S{j}"))

selected_links = st.sidebar.multiselect("Links", possible_links, default=possible_links[:num_switches])

# Input costs per link
costs = {}
for link in selected_links:
    cost = st.sidebar.number_input(f"Cost for link {link[0]}-{link[1]}", min_value=1, max_value=20, value=4)
    costs[link] = cost

if st.button("Initialize Topology"):
    switches = initialize_switches(num_switches, priorities, selected_links, costs)
    st.session_state['switches'] = switches
    st.session_state['round'] = 0
    st.session_state['running'] = True

if 'switches' in st.session_state:
    switches = st.session_state['switches']
    round_num = st.session_state.get('round', 0)
    running = st.session_state.get('running', False)

    col1, col2 = st.columns([1,1])

    with col1:
        st.write(f"### STP Simulation Round: {round_num}")
        updated = simulate_stp_step(switches)
        st.session_state['switches'] = switches
        st.session_state['round'] = round_num + 1

        net = draw_network(switches)
        with tempfile.NamedTemporaryFile(mode="r+", suffix=".html", delete=False) as tmp_file:
            net.save_graph(tmp_file.name)
            tmp_file.seek(0)
            html = tmp_file.read()
            st.components.v1.html(html, height=480, scrolling=True)

    with col2:
        st.write("### Port States and Timers")
        for sw in switches.values():
            st.write(f"**{sw.name} (Root ID: {sw.root_id}, Root Path Cost: {sw.root_path_cost})**")
            for port, info in sw.ports.items():
                st.write(f"- Port to {port}: Role={info['role']}, State={info['state']}, Timer={info['state_timer']}")

    if running:
        time.sleep(2)
        st.rerun()  # works in streamlit >= 1.30.0

    if st.button("Pause"):
        st.session_state['running'] = False
    if st.button("Resume"):
        st.session_state['running'] = True
